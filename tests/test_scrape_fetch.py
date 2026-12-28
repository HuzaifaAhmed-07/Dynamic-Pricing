from types import SimpleNamespace

import pytest
import requests

from pricing.scrape.fetch import Blocked, PageNotFound, PoliteFetcher, StoreUnavailable


class FakeStore:
    """Stands in for the internet and the clock."""

    def __init__(self, *replies, robots="User-agent: *\nDisallow: /cart"):
        self.replies = [(200, robots), *replies]
        self.time = 0.0
        self.request_times = []

    def get(self, url, headers, timeout, allow_redirects):
        assert not allow_redirects  # redirects must go through the same checks
        self.request_times.append(self.time)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        status, body, *extra = reply
        return SimpleNamespace(
            status_code=status,
            content=body.encode(),
            headers=extra[0] if extra else {},
            raise_for_status=lambda: None,
        )

    def sleep(self, seconds):
        self.time += seconds

    def fetcher(self):
        return PoliteFetcher(
            "https://shop.test", "test-agent", 3, self, self.sleep, lambda: self.time
        )


def test_waits_three_seconds_between_requests():
    store = FakeStore((200, "a"), (200, "b"))
    fetcher = store.fetcher()
    assert fetcher.get("/1") == b"a"
    assert fetcher.get("/2") == b"b"
    gaps = [b - a for a, b in zip(store.request_times, store.request_times[1:], strict=False)]
    assert len(gaps) == 2 and all(gap >= 3 for gap in gaps)


def test_obeys_robots_and_its_crawl_delay():
    store = FakeStore((200, "a"), robots="User-agent: *\nCrawl-delay: 10\nDisallow: /*?s=")
    fetcher = store.fetcher()
    fetcher.get("/ok")
    assert store.request_times[1] - store.request_times[0] >= 10
    with pytest.raises(Blocked):
        fetcher.get("/mouse?s=x")
    assert len(store.request_times) == 2  # the forbidden page was never requested


@pytest.mark.parametrize("reply", [(403, ""), (429, ""), (503, "", {"cf-mitigated": "challenge"})])
def test_stops_at_once_when_blocked(reply):
    store = FakeStore(reply, (200, "never"))
    with pytest.raises(Blocked):
        store.fetcher().get("/1")
    assert len(store.replies) == 1


def test_retries_a_timeout_after_a_long_wait():
    store = FakeStore(requests.ReadTimeout(), (522, ""), (200, "ok"))
    assert store.fetcher().get("/1") == b"ok"
    assert store.time >= 30 + 60


def test_gives_up_after_repeated_errors():
    store = FakeStore(*[(522, "")] * 4)
    with pytest.raises(StoreUnavailable):
        store.fetcher().get("/1")


def test_missing_page():
    with pytest.raises(PageNotFound):
        FakeStore((404, "")).fetcher().get("/1")


def test_redirects_obey_robots_and_the_waiting_time():
    store = FakeStore((302, "", {"Location": "/new"}), (200, "moved"))
    assert store.fetcher().get("/old") == b"moved"
    assert store.request_times[2] - store.request_times[1] >= 3
    store = FakeStore((302, "", {"Location": "/cart"}), (200, "never"))
    with pytest.raises(Blocked):
        store.fetcher().get("/old")
    assert len(store.replies) == 1


def test_redirect_to_another_site_is_not_followed():
    store = FakeStore((302, "", {"Location": "https://login.test/"}), (200, "never"))
    with pytest.raises(StoreUnavailable):
        store.fetcher().get("/old")
    assert len(store.replies) == 1
