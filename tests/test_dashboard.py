"""The dashboard, run without a browser."""

import io
import re
from html import unescape

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from pricing import service
from pricing.paths import REPORTS_DIR, ROOT

pytestmark = pytest.mark.skipif(
    not (service.INPUTS_FILE.is_file() and service.DAILY_FILE.is_file()),
    reason="no saved outputs here",
)
VIEWS = ("prices", "product", "how")
HIDDEN = re.compile("simulat|synthetic|truth", re.IGNORECASE)
SLIDERS = ("minimum_margin", "maximum_competitor_gap", "maximum_change")


@pytest.fixture
def home(monkeypatch):
    monkeypatch.syspath_prepend(ROOT / "dashboard")
    service.load.cache_clear()
    test = AppTest.from_file(str(ROOT / "dashboard" / "app.py"), default_timeout=30)
    return test.run()


@pytest.fixture
def product(home):
    return home.switch_page("views/product.py").run()


def words(app: AppTest) -> str:
    """All text on the page, without tags and styles."""
    text = " ".join(block.body for block in app.get("html") if "<style>" not in block.body)
    return unescape(re.sub("<[^>]+>", " ", text))


def table_rows(app: AppTest) -> list[str]:
    """SKUs in the home page's table, in order."""
    text = " ".join(block.body for block in app.get("html"))
    return re.findall(r'href="product\?product=(\d{5})"', text)


@pytest.mark.parametrize("view", VIEWS)
def test_every_page_opens(home, view):
    home.switch_page(f"views/{view}.py").run()
    assert not home.exception
    assert "Dynamic Pricing Engine" in words(home)
    assert words(home).rstrip().endswith("Dynamic Pricing Engine.")


# This week's prices


def test_home_agrees_with_the_report(home):
    report = pd.read_csv(REPORTS_DIR / "recommendations.csv", dtype={"sku": str}).set_index("sku")
    changes = report[report["action"] == "CHANGE"]
    assert f"{len(changes)} prices to change, {len(report) - len(changes)} to hold" in words(home)
    assert sorted(table_rows(home)) == sorted(report.index)
    assert table_rows(home)[0] == changes["expected_gain"].idxmax()
    for price in report["new_price"]:
        assert f"Rs. {price:,.0f}" in words(home)


def test_home_filters(home):
    items = service.load().items
    advice = {sku: service.optimize(sku) for sku in items}
    home.selectbox(key="category").set_value("ram").run()
    assert {items[sku]["category"] for sku in table_rows(home)} == {"ram"}
    home.selectbox(key="category").set_value("All categories").run()
    seen = []
    for action, right in (
        ("Raise", lambda row: row["price_change"] > 0),
        ("Cut", lambda row: row["price_change"] < 0),
        ("Hold", lambda row: row["action"] == "HOLD"),
    ):
        home.get("button_group")[0].set_value(action).run()
        assert table_rows(home) and all(right(advice[sku]) for sku in table_rows(home))
        seen += table_rows(home)
    assert sorted(seen) == sorted(items)
    home.get("button_group")[0].set_value("All").run()
    for text, count in (("AULA f75", 1), ("04760", 1), ("keyboards", 8)):
        home.text_input(key="words").set_value(text).run()
        assert len(table_rows(home)) == count, text


def test_home_without_a_match_can_be_cleared(home):
    home.text_input(key="words").set_value("no such thing").run()
    assert not home.exception
    assert "No product matches these filters" in words(home)
    next(button for button in home.button if button.label == "Clear filters").click().run()
    assert len(table_rows(home)) == len(service.load().items)


def test_download_agrees_with_the_report(home, monkeypatch):
    import ui

    saved = {}
    monkeypatch.setattr(
        "streamlit.delta_generator.DeltaGenerator.download_button",
        lambda self, label, data, *args, **kwargs: saved.update(data=data),
    )
    home.run()
    table = pd.read_csv(io.BytesIO(saved["data"]), dtype={"Code": str}).set_index("Code")
    report = pd.read_csv(REPORTS_DIR / "recommendations.csv", dtype={"sku": str}).set_index("sku")
    report = report.loc[table.index]
    assert len(table) == len(service.load().items)
    assert (table["Suggested price (Rs.)"] == report["new_price"]).all()
    assert (table["Reason"] == report["reason"]).all()
    assert (table["Expected profit gain (%)"] - report["expected_gain"] * 100).abs().max() < 0.06
    assert set(table["Category"]) == set(ui.CATEGORIES.values())


# Product


def test_product_page_shows_the_advice_of_the_service(product):
    advice = service.optimize("04760")
    assert f"Raise to Rs. {advice['new_price']:,.0f}" in words(product)
    assert advice["reason"] in words(product)


def test_changing_a_limit_updates_the_advice(product):
    before = words(product)
    product.slider(key="maximum_change").set_value(4).run()
    advice = service.optimize("04760", {"maximum_change": 0.04})
    assert not product.exception
    assert advice["reason"] in words(product)
    assert advice["reason"] not in before
    next(button for button in product.button if button.label == "Reset limits").click().run()
    assert service.optimize("04760")["reason"] in words(product)


@pytest.mark.parametrize("name", SLIDERS)
def test_every_slider_works_at_both_ends(product, name):
    for end in service.LIMIT_RANGES[name]:
        product.slider(key=name).set_value(round(end * 100)).run()
        assert not product.exception
        limits = {key: product.slider(key=key).value / 100 for key in SLIDERS}
        assert service.optimize("04760", limits)["reason"] in words(product)


def test_every_product_opens_from_the_search_box(product):
    for sku in service.load().items:
        product.selectbox(key="search").set_value(sku).run()
        assert not product.exception, sku
        assert product.selectbox(key="search").value is None  # ready for the next search
        advice = service.optimize(sku)
        assert f"code {sku}" in words(product)
        assert advice["reason"] in words(product), sku
        assert ("Hold at" in words(product)) == (advice["action"] == "HOLD")
        assert ("Memory prices jumped" in words(product)) == (advice["hold_reason"] == "excluded")


def test_revenue_mode_warns_exactly_when_profit_falls(product):
    product.get("button_group")[0].set_value("revenue").run()
    assert "Not recommended: profit falls 24%" in words(product)
    warned = 0
    for sku in service.load().items:
        product.selectbox(key="search").set_value(sku).run()
        assert not product.exception, sku
        advice = service.optimize(sku, None, "revenue")
        falls = advice["expected_profit_new"] < advice["expected_profit_now"]
        assert ("Not recommended" in words(product)) == falls, sku
        assert advice["reason"] in words(product)
        warned += falls
    assert 0 < warned < len(service.load().items)


def test_back_to_profit(product):
    product.get("button_group")[0].set_value("revenue").run()
    next(button for button in product.button if button.label == "Back to profit").click().run()
    assert "Not recommended" not in words(product)
    assert service.optimize("04760")["reason"] in words(product)


def test_the_product_page_shows_the_saved_store_prices(product):
    """The same file for everyone, so a deployed copy shows what this computer shows."""
    table = pd.read_csv(REPORTS_DIR / "store_prices.csv", dtype={"sku": str})
    assert set(table["sku"]) == set(service.load().items)
    for sku in table["sku"].unique()[::6]:
        product.selectbox(key="search").set_value(sku).run()
        for row in table[table["sku"] == sku].itertuples():
            assert row.url in on_screen(product)
            if row.stock != "not listed":
                assert f"Rs. {row.price:,.0f}" in on_screen(product)


def test_month_labels_stay_horizontal():
    import charts

    weeks = service.history("04760")
    for figure in (
        charts.price_history(weeks),
        charts.weekly_sales(weeks, weeks["week_start"].iloc[-1], 1.0),
    ):
        assert (figure.layout.xaxis.tickangle, figure.layout.xaxis.dtick) == (0, "M3")


# How it works


def test_cleaning_counts_agree_with_the_log(home):
    text = words(home.switch_page("views/how.py").run())
    log = pd.read_csv(REPORTS_DIR / "cleaning_log.csv")
    till = log[log["source"] == "pos"]
    for step in ("junk rows", "duplicates", "voids and tests"):
        assert f" {till.loc[till['step'] == step, 'removed'].sum():,} " in text
    repaired = till["reason"].str.contains("extra zero|misses a zero")
    assert f"typing errors corrected   {till.loc[repaired, 'changed'].sum()} " in re.sub(
        r"  +", "   ", text
    )


# Wording


def on_screen(app: AppTest) -> str:
    """Everything a page sends to the browser: text, widgets, and charts with their hover text."""
    return "\n".join(str(element.proto) for element in app.main)


def test_neutral_wording_on_every_page(home, monkeypatch):
    saved = []
    monkeypatch.setattr(
        "streamlit.delta_generator.DeltaGenerator.download_button",
        lambda self, label, data, *args, **kwargs: saved.append(data.decode("utf-8-sig")),
    )
    home.run()
    pages = [on_screen(home), saved[0]]
    pages.append(on_screen(home.switch_page("views/how.py").run()))
    product = home.switch_page("views/product.py").run()
    assert "hovertemplate" in on_screen(product)  # charts are part of the search
    for aim in ("profit", "revenue"):
        product.get("button_group")[0].set_value(aim).run()
        for sku in ("04760", "03330", "06890", "08050"):  # change, no price, no stock, RAM
            product.selectbox(key="search").set_value(sku).run()
            pages.append(on_screen(product))
    assert not [found for page in pages for found in HIDDEN.findall(page)]


# Before the pipeline has run


def test_missing_outputs_give_a_friendly_message(home, monkeypatch):
    def missing():
        raise service.NotReady("Run the pipeline first.")

    monkeypatch.setattr(service, "load", missing)
    home.run()
    assert not home.exception
    assert home.title[0].value == "The data is not ready"
