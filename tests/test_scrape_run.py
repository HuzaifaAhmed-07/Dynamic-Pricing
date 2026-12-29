from datetime import date

import pandas as pd
import pytest

from pricing.scrape import run
from pricing.scrape.fetch import Blocked, PageNotFound, StoreUnavailable
from pricing.scrape.parse import ListingPage, Product

DAY = date(2026, 12, 28)


@pytest.fixture(autouse=True)
def temporary_folders(tmp_path, monkeypatch):
    monkeypatch.setattr(run, "ROOT", tmp_path)
    monkeypatch.setattr(run, "LIVE_DIR", tmp_path / "live")
    monkeypatch.setattr(run, "SAVED_PAGES_DIR", tmp_path / "pages")
    monkeypatch.setattr(run, "WATCHLIST", tmp_path / "links.json")
    monkeypatch.setattr(run, "MATCHES", tmp_path / "matches.csv")
    monkeypatch.setattr(run, "MATCH_CHECK", tmp_path / "match_check.csv")
    monkeypatch.setattr(run, "DROPPED", tmp_path / "dropped.csv")
    monkeypatch.setattr(run, "LINKS", tmp_path / "product_links.csv")
    monkeypatch.setattr(run, "STORE_PRICES", tmp_path / "store_prices.csv")
    links = [("01000", "techarc", "a1"), ("01000", "techmatched", "m1"), ("02000", "techarc", "a2")]
    pd.DataFrame(links, columns=["sku", "store", "url"]).to_csv(run.LINKS, index=False)


def row(name="A"):
    return run.make_row(
        "techarc", "mice", Product(name=name, url=f"https://t.test/{name}", price=1)
    )


def fail(error):
    def collect():
        raise error

    return collect


def test_finished_store_is_saved_once():
    assert run.finish_store("techarc", DAY, lambda: [row()])
    assert run.snapshot_path("techarc", DAY).read_text(encoding="utf-8").count("\n") == 2
    # A second run the same day must not visit the store again.
    assert run.finish_store("techarc", DAY, fail(AssertionError("visited again")))


def test_failed_store_saves_nothing_and_can_be_retried():
    assert not run.finish_store("techarc", DAY, fail(StoreUnavailable("timeout")))
    assert not run.snapshot_path("techarc", DAY).exists()
    assert run.finish_store("techarc", DAY, lambda: [row()])


def test_blocked_store_is_not_retried_the_same_day():
    assert not run.finish_store("techarc", DAY, fail(Blocked("403")))
    assert not run.finish_store("techarc", DAY, lambda: [row()])
    assert run.finish_store("techarc", date(2026, 12, 29), lambda: [row()])


def test_one_failing_store_does_not_stop_the_other(monkeypatch):
    def scrape(store, settings, fetcher):
        if store == "techarc":
            raise StoreUnavailable("timeout")
        return [row()]

    monkeypatch.setattr(run, "scrape_listing_store", scrape)
    monkeypatch.setattr(run, "scrape_junaidtech", lambda day, limit, fetcher: [row()])
    monkeypatch.setattr(run, "now", lambda: run.datetime(2026, 12, 28))
    assert run.run() == 1
    assert run.STORE_PRICES.exists()  # the command updates it even if one store fails
    assert run.snapshot_path("techmatched", DAY).exists()
    assert run.snapshot_path("junaidtech", DAY).exists()
    assert not run.snapshot_path("techarc", DAY).exists()


class FakeAdapter:
    """Three pages; the third does not exist."""

    @staticmethod
    def page_path(path, page):
        return f"{path}{page}"

    @staticmethod
    def parse_listing(html):
        name = html.decode()
        products = [] if name == "empty" else [Product(name=name, url=name, price=1)]
        return ListingPage(products, last_page=3)


def test_listing_store_reads_until_the_last_page(monkeypatch):
    class Fetcher:
        def get(self, path):
            if path.endswith("3"):
                raise PageNotFound(path)
            return path.encode()

    monkeypatch.setitem(run.ADAPTERS, "techarc", FakeAdapter)
    settings = {"categories": {"mice": "/m/", "fans": None}}
    rows = run.scrape_listing_store("techarc", settings, Fetcher())
    assert [r["name"] for r in rows] == ["/m/1", "/m/2"]


def test_empty_page_means_the_layout_changed(monkeypatch):
    class Fetcher:
        def get(self, path):
            return b"empty"

    monkeypatch.setitem(run.ADAPTERS, "techarc", FakeAdapter)
    with pytest.raises(StoreUnavailable):
        run.scrape_listing_store("techarc", {"categories": {"mice": "/m/"}}, Fetcher())


def test_junaidtech_visits_matching_pages_and_skips_dead_links():
    base = "https://j.test/product/"
    shown = [f"{base}razer-viper-v3-pro-gaming-mouse", f"{base}razer-viper-v3-pro-mouse-white"]
    other = f"{base}tp-link-switch"
    listing = Product(name="Razer Viper V3 Pro Wireless Gaming Mouse", url="u", price=100)
    run.save_rows(run.snapshot_path("techmatched", DAY), [run.make_row("t", "mice", listing)])
    data = '{"@type": "Product", "name": "Razer Viper V3 Pro", "offers": {"price": "90"}}'
    visited = []

    class Fetcher:
        def get(self, path):
            visited.append(path)
            if path == "/sitemap.xml":
                return "".join(f"<loc>{link}</loc>" for link in [*shown, other]).encode()
            if path == shown[1]:
                raise PageNotFound(path)
            return f'<script type="application/ld+json">{data}</script>'.encode()

    rows = run.scrape_junaidtech(DAY, 100, Fetcher())
    assert sorted(visited[1:]) == shown
    assert [(r["category"], r["price"]) for r in rows] == [("mice", 90)]
    assert not run.WATCHLIST.exists()  # Techarc is missing, so choose again next time


def test_missing_middle_page_is_not_a_complete_store(monkeypatch):
    class Fetcher:
        def get(self, path):
            if path.endswith("2"):
                raise PageNotFound(path)
            return path.encode()

    monkeypatch.setitem(run.ADAPTERS, "techarc", FakeAdapter)
    with pytest.raises(StoreUnavailable):
        run.scrape_listing_store("techarc", {"categories": {"mice": "/m/"}}, Fetcher())


def test_unreadable_product_pages_are_not_a_complete_store(monkeypatch):
    good = b'<script type="application/ld+json">{"@type": "Product", "name": "A"}</script>'
    monkeypatch.setattr(run, "junaidtech_links", lambda *_: [f"mouse-{n}" for n in range(10)])

    class Fetcher:
        def get(self, path):
            return good if path == "mouse-0" else b"new layout"

    with pytest.raises(StoreUnavailable):
        run.scrape_junaidtech(DAY, 100, Fetcher())


def test_raw_stays_unchanged_and_every_drop_is_logged():
    def save(store, *products):
        rows = [run.make_row(store, "mice", Product(n, f"{store}/{n}", p)) for n, p in products]
        run.save_rows(run.snapshot_path(store, DAY), rows)

    save("techarc", ("Razer Cobra Mouse", 171), ("Razer Basilisk V3 Mouse", 50))
    save("techmatched", ("Razer Cobra Mouse", 100), ("Razer Viper V3 Mouse (Box Open)", 80))
    before = {p: p.read_bytes() for p in run.LIVE_DIR.rglob("*.csv")}
    run.write_matches(DAY)
    assert {p: p.read_bytes() for p in run.LIVE_DIR.rglob("*.csv")} == before

    log = pd.read_csv(run.DROPPED).set_index("product")
    assert set(log.index) == {"Razer Cobra Mouse", "Razer Viper V3 Mouse (Box Open)"}
    cobra, viper = log.loc["Razer Cobra Mouse"], log.loc["Razer Viper V3 Mouse (Box Open)"]
    assert (cobra["techarc_price"], cobra["techmatched_price"]) == (171, 100)
    assert "1.71 times" in cobra["reason"]
    assert (viper["techmatched_price"], viper["reason"]) == (80, "not new: box open")
    assert pd.read_csv(run.MATCHES)["model"].tolist() == ["Razer Basilisk V3 Mouse"]


def store_prices() -> dict[tuple[str, str], tuple]:
    table = pd.read_csv(run.STORE_PRICES, dtype=str, keep_default_na=False)
    assert list(table) == ["sku", "store", "price", "stock", "url", "scraped_on"]
    return {(r.sku, r.store): (r.price, r.stock, r.scraped_on) for r in table.itertuples()}


def save_listings(day: date, store: str, *products: tuple) -> None:
    rows = [run.make_row(store, "mice", Product("A", url, price, in_stock=stock))
            for url, price, stock in products]  # fmt: skip
    run.save_rows(run.snapshot_path(store, day), rows)


def test_store_prices_hold_the_latest_day_of_our_own_products_only():
    later = date(2026, 12, 29)
    save_listings(DAY, "techarc", ("a1", 100, True), ("a2", 50, False))
    save_listings(DAY, "techmatched", ("m1", 110, None))
    save_listings(later, "techarc", ("a1", 105, True), ("not ours", 9, True))
    run.write_store_prices()
    assert store_prices() == {
        ("01000", "techarc"): ("105", "yes", "2026-12-29"),
        ("01000", "techmatched"): ("110", "unknown", "2026-12-28"),  # not read on the 29th
        ("02000", "techarc"): ("", "not listed", "2026-12-29"),
    }


def test_store_prices_survive_on_a_computer_without_the_scraped_files():
    later = date(2026, 12, 29)
    save_listings(later, "techarc", ("a1", 105, True), ("a2", 50, True))
    save_listings(later, "techmatched", ("m1", 110, True))
    run.write_store_prices()
    before = store_prices()
    for path in run.LIVE_DIR.rglob("*.csv"):
        path.unlink()
    run.write_store_prices()
    assert store_prices() == before
    save_listings(DAY, "techarc", ("a1", 1, True))  # older than the saved table
    save_listings(date(2026, 12, 30), "techmatched", ("m1", 120, True))
    run.write_store_prices()
    expected = {("01000", "techmatched"): ("120", "yes", "2026-12-30")}
    assert {key: tuple(v) for key, v in store_prices().items()} == before | expected
