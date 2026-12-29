"""Daily price snapshot. Each store is saved on its own, only when all its pages finish."""

import csv
import json
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd

from pricing.config import load_config
from pricing.paths import CLEAN_DIR, CONFIG_DIR, RAW_DIR, REFERENCE_DIR, REPORTS_DIR, ROOT
from pricing.scrape import STORE_PRICES_FILE, junaidtech, techarc, techmatched
from pricing.scrape.fetch import Blocked, PageNotFound, PoliteFetcher, StoreUnavailable
from pricing.scrape.match import (
    choose_links,
    drop_price_gaps,
    guess_category,
    matched_table,
    not_new_reason,
    pick_for_checking,
)
from pricing.scrape.parse import Product

LIVE_DIR = RAW_DIR / "competitors" / "live"
SAVED_PAGES_DIR = ROOT / "tests" / "fixtures" / "html"  # ignored by git
WATCHLIST = REFERENCE_DIR / "junaidtech_links.json"  # the same pages every day
MATCHES = CLEAN_DIR / "competitor_matches.csv"
MATCH_CHECK = CLEAN_DIR / "match_check.csv"  # filled in by a person, never overwritten
DROPPED = REPORTS_DIR / "dropped_products.csv"
LINKS = CONFIG_DIR / "product_links.csv"  # the store pages of our 60 products
STORE_PRICES = STORE_PRICES_FILE
ADAPTERS = {"techarc": techarc, "techmatched": techmatched}
MAX_UNREADABLE_SHARE = 0.1  # more than this means the page layout changed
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
                if page < last_page or page == 1:
                    raise StoreUnavailable(f"page {page} of {last_page} missing: {path}") from None
                break  # the last page can vanish when a product is removed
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


def load_snapshot(day: date) -> pd.DataFrame:
    """All stores finished on `day`, one row per listing."""
    files = sorted((LIVE_DIR / day.isoformat()).glob("*.csv"))
    if not files:
        return pd.DataFrame(columns=COLUMNS)
    return pd.concat([pd.read_csv(path) for path in files], ignore_index=True)


def junaidtech_links(fetcher: PoliteFetcher, day: date, limit: int) -> list[str]:
    """Product pages to visit. Chosen once, so prices can be compared from day to day."""
    if WATCHLIST.exists():
        return json.loads(WATCHLIST.read_text(encoding="utf-8"))[:limit]
    table = matched_table(load_snapshot(day))
    links = junaidtech.product_links(fetcher.get(junaidtech.SITEMAP_PATH))
    names = {link: junaidtech.name_from_link(link) for link in links}
    chosen = choose_links(table.rename(columns={"model": "name"}), names, limit)
    # With a store missing, use the list today but choose again next time.
    if chosen and all(snapshot_path(store, day).exists() for store in ADAPTERS):
        WATCHLIST.parent.mkdir(parents=True, exist_ok=True)
        WATCHLIST.write_text(json.dumps(chosen, indent=1), encoding="utf-8")
    return chosen


def scrape_junaidtech(day: date, limit: int, fetcher: PoliteFetcher) -> list[Row]:
    """Visit the chosen product pages. Links in the sitemap may be dead: skip those."""
    links = junaidtech_links(fetcher, day, limit)
    rows, dead, unreadable = [], 0, 0
    for number, link in enumerate(links):
        try:
            html = fetcher.get(link)
        except PageNotFound:
            dead += 1
            continue
        product = junaidtech.parse_product(html, link)
        if product is None:
            unreadable += 1
            continue
        if number < 5:
            keep_sample_page("junaidtech", f"product{number + 1}", html)
        category = guess_category(junaidtech.name_from_link(link)) or guess_category(product.name)
        rows.append(make_row("junaidtech", category, product))
    print(
        f"  junaidtech: {len(rows)} products, {dead} dead links, {unreadable} unreadable",
        flush=True,
    )
    if not rows or unreadable > MAX_UNREADABLE_SHARE * len(links):
        raise StoreUnavailable(f"{unreadable} of {len(links)} product pages could not be read")
    return rows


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

    settings = config["stores"]["junaidtech"]
    limit = settings["max_product_pages"]
    # The first time, it needs models from the other stores to know what to look up.
    if any(done) or WATCHLIST.exists():
        fetcher = make_fetcher(settings, config)
        done.append(finish_store("junaidtech", day, lambda: scrape_junaidtech(day, limit, fetcher)))
    write_matches(day)
    write_store_prices()
    return 0 if all(done) and len(done) == len(ADAPTERS) + 1 else 1


def write_store_prices() -> None:
    """Save the latest price of our own products, one row per store link.

    A store that could not be read keeps its earlier prices, with their earlier date.
    """
    links = pd.read_csv(LINKS, dtype=str)
    columns = ["sku", "store", "price", "stock", "url", "scraped_on"]
    saved = pd.DataFrame(columns=columns)
    if STORE_PRICES.exists():
        saved = pd.read_csv(STORE_PRICES, dtype={"sku": str})
    parts = []
    for store, wanted in links.groupby("store"):
        earlier = saved[(saved["store"] == store) & saved["url"].isin(wanted["url"])]
        files = sorted(LIVE_DIR.glob(f"*/{store}.csv"))
        # The folder name is the day. On another computer the saved table may be the newer one.
        if not files or any(earlier["scraped_on"] > files[-1].parent.name):
            parts.append(earlier)
            continue
        listings = pd.read_csv(files[-1]).drop_duplicates("url")[["url", "price", "in_stock"]]
        rows = wanted.merge(listings.rename(columns={"in_stock": "stock"}), on="url", how="left")
        rows["stock"] = rows["stock"].fillna("not listed")
        parts.append(rows.assign(scraped_on=files[-1].parent.name))
    parts = [part for part in parts if len(part)]
    if not parts:
        print("No store price of our products is known yet")
        return
    table = pd.concat(parts)[columns].sort_values(["sku", "store"])
    STORE_PRICES.parent.mkdir(parents=True, exist_ok=True)
    table.to_csv(STORE_PRICES, index=False, float_format="%.10g", lineterminator="\n")
    print(f"{len(table)} store prices of {table['sku'].nunique()} products in {STORE_PRICES.name}")


def read_rejected() -> list[set[str]]:
    """Links of each match that was marked "no" in the hand check."""
    if not MATCH_CHECK.exists():
        return []
    check = pd.read_csv(MATCH_CHECK, encoding="utf-8-sig")
    answers = check["same_model"].astype(str).str.strip().str.lower()
    return [set(row.dropna()) for _, row in check[answers == "no"].filter(regex="_url$").iterrows()]


def dropped_products(day: date, listings: pd.DataFrame, too_far: pd.DataFrame) -> pd.DataFrame:
    """One line per dropped product, with its prices and the reason."""
    limit = load_config("scrape")["matching"]["max_price_ratio"]
    lines = []
    for row in listings.itertuples():
        if reason := not_new_reason(row.name, row.category, row.condition):
            lines.append(
                {"category": row.category, "product": row.name, f"{row.store}_price": row.price}
                | {"reason": reason}
            )
    for row in too_far.to_dict("records"):
        prices = {key: value for key, value in row.items() if key.endswith("_price")}
        reason = f"highest price is {row['price_ratio']} times the lowest, limit {limit}"
        lines.append(
            {"category": row["category"], "product": row["model"], **prices, "reason": reason}
        )
    stores = [f"{store}_price" for store in (*ADAPTERS, "junaidtech")]
    columns = ["date", "category", "product", *stores, "reason"]
    return pd.DataFrame(lines, columns=columns).assign(date=day.isoformat())


def write_matches(day: date) -> None:
    """Match today's finished stores and save one row per model."""
    listings = load_snapshot(day)
    if listings.empty:
        print("No store finished, so there is nothing to match")
        return
    limit = load_config("scrape")["matching"]["max_price_ratio"]
    table, too_far = drop_price_gaps(matched_table(listings, read_rejected()), limit)
    dropped = dropped_products(day, listings, too_far)
    DROPPED.parent.mkdir(parents=True, exist_ok=True)
    dropped.to_csv(DROPPED, index=False, lineterminator="\n")
    print(f"Dropped {len(too_far)} models for price gaps, {len(dropped) - len(too_far)} not new")
    MATCHES.parent.mkdir(parents=True, exist_ok=True)
    table.to_csv(MATCHES, index=False, lineterminator="\n")
    several = table[table["n_stores"] >= 2]
    print(f"{len(listings)} listings, {len(table)} models, {len(several)} in 2 or more stores")
    print(several.groupby("category").size().to_string())
    if not MATCH_CHECK.exists() and listings["store"].nunique() == len(ADAPTERS) + 1:
        count = load_config("scrape")["matching"]["hand_checked"]
        check = pick_for_checking(table, count, load_config("settings")["seed"])
        check.insert(0, "same_model", "")  # yes or no
        check.to_csv(MATCH_CHECK, index=False, encoding="utf-8-sig")  # so Excel shows it properly
        print(f"Matches to check by hand: {MATCH_CHECK.relative_to(ROOT)}")
