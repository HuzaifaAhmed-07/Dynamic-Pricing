"""Download pages politely: obey robots.txt, wait between requests, stop when blocked."""

import time
from collections.abc import Callable
from urllib.parse import urljoin

import requests
from protego import Protego

RETRY_WAITS = (30, 60, 120)  # seconds; long, because a struggling server needs a rest


class Blocked(Exception):
    """The store does not want this visit. Never retry or work around it."""


class StoreUnavailable(Exception):
    """The store kept timing out or returning errors. It can be retried later."""


class PageNotFound(Exception):
    """The page does not exist (404)."""


class PoliteFetcher:
    """Fetch pages from one store."""

    def __init__(
        self,
        base_url: str,
        user_agent: str,
        min_seconds: float,
        session: requests.Session | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.base_url = base_url
        self.user_agent = user_agent
        self.min_seconds = min_seconds
        self.session = session or requests.Session()
        self.sleep = sleep
        self.clock = clock
        self.last_request: float | None = None
        self.robots: Protego | None = None

    def get(self, path: str) -> bytes:
        """Return the page body, or raise Blocked, StoreUnavailable or PageNotFound."""
        url = urljoin(self.base_url, path)
        if self.robots is None:
            self._load_robots()
        if not self.robots.can_fetch(url, self.user_agent):
            raise Blocked(f"robots.txt forbids {url}")
        return self._request(url)

    def _load_robots(self) -> None:
        try:
            text = self._request(urljoin(self.base_url, "/robots.txt")).decode("utf-8", "replace")
        except PageNotFound:
            text = ""
        self.robots = Protego.parse(text)
        self.min_seconds = max(self.min_seconds, self.robots.crawl_delay(self.user_agent) or 0)

    def _request(self, url: str) -> bytes:
        problem = ""
        for wait in (0, *RETRY_WAITS):
            if wait:
                print(f"  {problem}; waiting {wait}s before retrying {url}", flush=True)
                self.sleep(wait)
            self._wait_for_turn()
            try:
                response = self.session.get(
                    url, headers={"User-Agent": self.user_agent}, timeout=45
                )
            except (requests.Timeout, requests.ConnectionError) as error:
                problem = type(error).__name__
                continue
            finally:
                self.last_request = self.clock()
            status = response.status_code
            challenged = response.headers.get("cf-mitigated") == "challenge"
            if challenged or status in (401, 403, 429):
                raise Blocked(f"HTTP {status} from {url}")
            if status == 404:
                raise PageNotFound(url)
            if status >= 500:
                problem = f"HTTP {status}"
                continue
            response.raise_for_status()
            return response.content
        raise StoreUnavailable(f"{problem} from {url}")

    def _wait_for_turn(self) -> None:
        if self.last_request is not None:
            remaining = self.min_seconds - (self.clock() - self.last_request)
            if remaining > 0:
                self.sleep(remaining)
