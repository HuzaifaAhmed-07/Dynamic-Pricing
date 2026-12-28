import numpy as np
import pandas as pd
import pytest

from pricing.config import load_config
from pricing.simulate.products import PRICE_COLUMNS, check_products, load_products, make_barcode
from pricing.simulate.run import daily_truth, simulate
from pricing.simulate.shop import spells
from pricing.simulate.world import WEEKDAYS, month_factors

CONFIG = load_config("simulator")


@pytest.fixture(scope="module")
def result():
    return simulate(42)


@pytest.fixture(scope="module")
def completed(result):
    """Counter sales less returns, plus delivered online orders."""
    ledger = result[1].ledger
    return ledger[(ledger["channel"] == "counter") | (ledger["outcome"] == "completed")]


@pytest.fixture(scope="module")
def category(result):
    products = result[0].products
    return dict(zip(products["sku"], products["category"], strict=True))


def test_product_list_is_saved_and_valid():
    products = load_products(CONFIG, 42)
    assert len(products) == 60
    check_products(products, CONFIG["categories"])
    prices = products[PRICE_COLUMNS]
    limit = load_config("scrape")["matching"]["max_price_ratio"]
    assert (prices.max(axis=1) / prices.min(axis=1)).max() <= limit
    assert products["sku"].str.fullmatch(r"0\d{4}").all()
    with pytest.raises(ValueError, match="wrong number"):
        check_products(products.iloc[1:], CONFIG["categories"])


def test_barcode_check_digit():
    code = make_barcode(3, 12345678)
    assert len(code) == 13
    assert sum(int(d) * (3 if i % 2 else 1) for i, d in enumerate(code)) % 10 == 0


def test_completed_sales_reach_the_interview_level(completed):
    per_day = completed["quantity"].sum() / 730
    assert per_day == pytest.approx(CONFIG["items_per_day"], rel=0.05)
    at_counter = completed.loc[completed["channel"] == "counter", "quantity"].sum()
    share = at_counter / completed["quantity"].sum()
    assert share == pytest.approx(CONFIG["counter_share"], abs=0.02)


def test_category_shares(completed, category):
    units = completed.groupby(completed["sku"].map(category))["quantity"].sum()
    for name, wanted in CONFIG["categories"].items():
        assert units[name] / units.sum() == pytest.approx(wanted["unit_share"], abs=0.02)


def test_order_outcomes_and_counter_returns(result):
    ledger = result[1].ledger
    sales = ledger[ledger["kind"] == "sale"]
    online = sales[sales["channel"] == "online"]
    rates = online["outcome"].value_counts(normalize=True)
    assert rates["cancelled"] == pytest.approx(0.12, abs=0.015)
    assert rates["refused"] + rates["returned"] == pytest.approx(0.05, abs=0.01)
    counter = sales[sales["channel"] == "counter"]
    assert set(counter["outcome"]) == {"completed", "returned"}
    returns = ledger[ledger["kind"] == "return"]
    assert (returns["channel"] == "counter").all()
    assert (returns["quantity"] < 0).all()
    assert len(returns) / len(counter) == pytest.approx(0.01, rel=0.3)


def test_interview_peak_is_not_hidden_by_kaggle_months(result):
    factors = month_factors(CONFIG, load_config("calibration")["month_factors"]["value"])
    assert set(factors["counter"].values()) == {1.0, 1.5}
    for channel, months in factors.items():
        assert months[8] == months[9] == 1.5, channel
        assert max(v for m, v in months.items() if m not in (8, 9)) < 1.25
    world = result[0]
    # Demand of an average day, without online sale days, which are a separate effect.
    for channel, expected in world.expected.items():
        usual = ~world.closed & ~world.sale_day
        month = pd.Series(expected.sum(axis=1)[usual], index=world.days[usual])
        for year in (2025, 2026):
            means = month[month.index.year == year].groupby(lambda d: d.month).mean()
            assert set(means.nlargest(2).index) == {8, 9}, (channel, year)


def test_closed_days_sell_nothing(result):
    world, shop = result
    closed = world.days[world.closed]
    assert len(closed) == 12
    assert not shop.ledger["date"].isin(closed).any()


def test_sale_days_are_marked_and_busier_online_only(result):
    world = result[0]
    assert world.sale_day.sum() == 24
    near = np.convolve(world.sale_day, np.ones(15), "same").astype(bool)
    near &= ~world.sale_day & ~world.closed
    for channel, low, high in (("online", 2.4, 3.6), ("counter", 0.8, 1.2)):
        total = world.expected[channel].sum(axis=1)
        assert low < total[world.sale_day].mean() / total[near].mean() < high


def test_stock_is_consistent_and_runs_out_three_to_six_times(result):
    world, shop = result
    stock = shop.stock
    assert (stock["closing"] == stock["opening"] + stock["in"] - stock["out"]).all()
    assert (stock["closing"] >= 0).all()
    follows = stock.groupby("sku")["closing"].shift() == stock["opening"]
    assert follows[stock["date"] > world.days[0]].all()
    open_days = stock[~stock["date"].isin(world.days[world.closed])]
    counts = open_days.groupby("sku")["short"].apply(lambda s: spells(s.to_numpy()))
    assert counts.between(3, 6).all()


def test_sales_never_exceed_demand(result):
    daily = daily_truth(*result)
    assert len(daily) == 730 * 60
    for channel in ("counter", "online"):
        assert (daily[f"sold_{channel}"] <= daily[f"demand_{channel}"]).all()
    asked = daily["demand_counter"] + daily["demand_online"]
    lost = asked > daily["sold_counter"] + daily["sold_online"]
    assert (daily.loc[lost, "status"] == "stockout").all()


def test_supply_shock(result, category):
    world = result[0]
    before = world.days.get_loc("2025-09-30")
    names = world.products["category"]
    for name, low, high in (("ram", 2.0, 2.5), ("usb_drives", 1.25, 1.4), ("mice", 1.0, 1.1)):
        columns = (names == name).to_numpy()
        ratio = world.cost[-1, columns] / world.cost[before, columns]
        assert ((ratio >= low) & (ratio <= high)).all(), name


def test_prices_end_at_the_scraped_level(result):
    world = result[0]
    for name, store in CONFIG["competitors"].items():
        today = world.products[f"{store}_price"].to_numpy()
        missing = np.isnan(world.competitors[name])
        assert (missing == np.isnan(today)).all()  # a missing store is never filled in
        ratio = world.competitors[name][-1] / today
        assert np.nanmax(np.abs(ratio - 1)) < 0.15
    limit = CONFIG["prices"]["mispricing"]["limit"]
    assert (world.products["mispricing"].abs() <= limit).all()
    assert (world.price >= world.cost).all()


def test_prices_rise_before_eid(result):
    world = result[0]
    eid = world.days.get_loc("2025-06-07")
    rise = world.price[eid - 14] / world.price[eid - 15]
    assert 1.02 < np.median(rise) < 1.08


def test_margin_and_elasticity_are_linked(result):
    products = result[0].products
    margin = 1 - products["final_cost"] / products["reference_price"]
    assert np.allclose(margin, 1 / products["elasticity"].abs())


def test_simulation_is_repeatable(result):
    again = simulate(42)
    pd.testing.assert_frame_equal(result[1].ledger, again[1].ledger)
    other = simulate(43)

    assert (other[0].demand["online"] != result[0].demand["online"]).any()


def test_weekday_names_follow_pandas():
    assert WEEKDAYS[pd.Timestamp("2026-12-28").day_of_week] == "Mon"
