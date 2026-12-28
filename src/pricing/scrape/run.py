"""Daily price snapshot. Each store is saved on its own, only when all its pages finish."""

import csv
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from pricing.config import load_config
from pricing.paths import RAW_DIR, ROOT
from pricing.scrape import techarc, techmatched
from pricing.scrape.fetch import Blocked, PageNotFound, PoliteFetcher, StoreUnavailable
from pricing.scrape.parse import Product

LIVE_DIR = RAW_DIR / "competitors" / "live"
SAVED_PAGES_DIR = ROOT / "tests" / "fixtures" / "html"  # ignored by git
ADAPTERS = {"techarc": techarc, "techmatched": techmatched}
COLUMNS = [
    "scraped_at",
    "store",
    "category",
    "name",
    "brand",
    "price",
    "old_price",
    "in_stock",
    "condition",
    "url",
]

Row = dict[str, Any]


def now() -> datetime:
    """Current time in the shop's time zone."""
    return datetime.now(ZoneInfo(load_config("settings")["timezone"]))


def snapshot_path(store: str, day: date) -> Path:
    """Where a finished store is saved. The file existing means the store is complete."""
    return LIVE_DIR / day.isoformat() / f"{store}.csv"


def make_row(store: str, category: str, product: Product) -> Row:
    """Turn a parsed product into one line of the raw file."""
    stock = {True: "yes", False: "no", None: "unknown"}[product.in_stock]
    return {
        "scraped_at": now().isoformat(timespec="seconds"),
        "store": store,
        "category": category,
        "name": product.name,
        "brand": product.brand,
        "price": product.price,
        "old_price": product.old_price,
        "in_stock": stock,
        "condition": "used" if product.used else "new",
        "url": product.url,
    }


def save_rows(path: Path, rows: Iterable[Row]) -> None:
    """Write the whole file, then give it its final name, so a half file never looks complete."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    with temporary.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    temporary.replace(path)


def keep_sample_page(store: str, label: str, html: bytes) -> None:
    """Keep the first copy of a page for tests and as the demo backup."""
    path = SAVED_PAGES_DIR / f"{store}_{label}.html"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(html)


def scrape_listing_store(store: str, settings: dict[str, Any], fetcher: PoliteFetcher) -> list[Row]:
    """Read every listing page of every category the store has."""
    adapter = ADAPTERS[store]
    rows: dict[str, Row] = {}  # by URL, so a product in two categories is kept once
    for category, path in settings["categories"].items():
        if path is None:
            continue
        page, last_page, found = 1, 1, 0
        while page <= last_page:
            try:
                html = fetcher.get(adapter.page_path(path, page))
            except PageNotFound:
                if page == 1:
                    raise StoreUnavailable(f"category page is gone: {path}") from None
                break  # past the last page
            listing = adapter.parse_listing(html)
            if not listing.products:
                raise StoreUnavailable(f"no products on {path} page {page}; layout changed?")
            if page == 1:
                keep_sample_page(store, category, html)
            for product in listing.products:
                rows.setdefault(product.url, make_row(store, category, product))
            found += len(listing.products)
            last_page = max(last_page, listing.last_page)
            page += 1
        print(f"  {store}: {category} {found} products from {page - 1} pages", flush=True)
    return list(rows.values())


def finish_store(store: str, day: date, collect: Callable[[], list[Row]]) -> bool:
    """Collect and save one store. Return True when today's file is complete."""
    path = snapshot_path(store, day)
    blocked = path.with_suffix(".blocked")
    if path.exists():
        print(f"{store}: already complete for {day}")
        return True
    if blocked.exists():
        print(f"{store}: blocked us today, not trying again")
        return False
    try:
        rows = collect()
    except Blocked as error:
        blocked.parent.mkdir(parents=True, exist_ok=True)
        blocked.write_text(f"{error}\n", encoding="utf-8")
        print(f"{store}: BLOCKED, stopping. {error}")
        return False
    except Exception as error:  # one store's failure must never lose another store's data
        print(f"{store}: NOT SAVED, run the command again later. {type(error).__name__}: {error}")
        return False
    save_rows(path, rows)
    print(f"{store}: saved {len(rows)} products to {path.relative_to(ROOT)}")
    return True


def make_fetcher(settings: dict[str, Any], config: dict[str, Any]) -> PoliteFetcher:
    """Create the downloader for one store."""
    wait = config["min_seconds_between_requests"]
    return PoliteFetcher(settings["base_url"], config["user_agent"], wait)


def run() -> int:
    """Take today's snapshot. Return 1 if any store is still incomplete."""
    config = load_config("scrape")
    day = now().date()

    def one_store(store: str) -> bool:
        settings = config["stores"][store]
        fetcher = make_fetcher(settings, config)
        return finish_store(store, day, lambda: scrape_listing_store(store, settings, fetcher))

    # Different servers, so they can run side by side; each keeps its own 3 second gap.
    with ThreadPoolExecutor() as pool:
        done = list(pool.map(one_store, ADAPTERS))
    return 0 if all(done) else 1
