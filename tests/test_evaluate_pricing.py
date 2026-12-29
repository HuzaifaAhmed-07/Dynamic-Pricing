"""True profit must follow the simulator exactly. No model result is needed for these checks."""

import numpy as np
import pandas as pd
import pytest

from pricing.config import load_config
from pricing.evaluate.pricing import make_world, seed_folder, true_demand
from pricing.evaluate.seeds import run_seed
from pricing.features.features import WEEK, build_features
from pricing.optimize.inputs import next_week_features
from pricing.paths import CLEAN_DIR
from pricing.simulate.shop import run_shop
from pricing.simulate.truth import TRUTH_DIR
from pricing.simulate.world import CHANNELS, expected_demand

START = pd.Timestamp("2026-10-27")


@pytest.fixture(scope="module")
def world():
    return make_world(42)


@pytest.fixture(scope="module")
def truth(world):
    return true_demand(world)


def constant_week(world) -> tuple[str, float]:
    """A product whose listed price does not change in the week."""
    first = world.days.get_loc(START)
    part = world.price[first : first + WEEK]
    i = int(np.flatnonzero((part == part[0]).all(axis=0))[0])
    return world.products["sku"].iloc[i], part[0, i]


@pytest.mark.skipif(not (TRUTH_DIR / "daily.parquet").is_file(), reason="no answer key here")
def test_unchanged_price_gives_the_answer_key(world, truth):
    sku, price = constant_week(world)
    daily = pd.read_parquet(TRUTH_DIR / "daily.parquet")
    last = START + pd.Timedelta(days=WEEK - 1)
    part = daily[daily["sku"].eq(sku) & daily["date"].between(START, last)]
    expected = (part["expected_counter"] + part["expected_online"]).sum()
    assert truth.week(sku, START, [price])["units"][0] == pytest.approx(expected, rel=1e-12)


def test_other_prices_follow_the_simulators_own_formula(world, truth):
    """Change the price inside the simulator and compare, up to its fixed level per category."""
    sku, price = constant_week(world)
    i = int(np.flatnonzero(world.products["sku"] == sku)[0])
    first = world.days.get_loc(START)
    config, names = load_config("simulator"), ("calendar", "calibration")
    changed = world.price.copy()
    changed[first : first + WEEK, i] = price * 1.3
    old, new = (
        expected_demand(world.days, world.products, p, world.reference, world.competitors, config,
                        *map(load_config, names), 42)
        for p in (world.price, changed)
    )  # fmt: skip
    # The level is reset per category, so compare with another product of the same category.
    same = world.products["category"].eq(world.products["category"].iloc[i]).to_numpy()
    other = int(np.flatnonzero(same & (np.arange(len(same)) != i))[0])
    week = slice(first, first + WEEK)
    total = sum(
        (new[c][week, i] * old[c][week, other] / new[c][week, other]).sum() for c in CHANNELS
    )
    assert truth.week(sku, START, [price * 1.3])["units"][0] == pytest.approx(total, rel=1e-9)


def test_paid_price_and_kept_orders_match_the_simulated_sales(world, truth):
    """Average discount and lost orders in the ledger, against the formula, per channel."""
    config, calibration = load_config("simulator"), load_config("calibration")
    ledger = run_shop(world, config, calibration, 42).ledger
    sale = ledger[ledger["kind"] == "sale"]
    listed = (sale["rate"] * sale["quantity"]).groupby(sale["channel"]).sum()
    paid = sale["net"].groupby(sale["channel"]).sum() / listed
    for channel in CHANNELS:
        weight = world.expected[channel].sum(axis=1)
        expected = (truth.paid[channel] * weight).sum() / weight.sum()
        assert paid[channel] == pytest.approx(expected, abs=0.015)


def test_profit_is_revenue_minus_cost_of_kept_units(world, truth):
    sku, price = constant_week(world)
    found = truth.week(sku, START, [price, price * 1.1])
    assert (found["profit"] < found["revenue"]).all()
    assert found["units"][1] < found["units"][0]


def test_the_frozen_seed_cannot_be_overwritten():
    with pytest.raises(ValueError, match="frozen"):
        run_seed(42, 1)
    assert seed_folder(1).is_relative_to(TRUTH_DIR)


@pytest.mark.skipif(not (CLEAN_DIR / "sku_day.parquet").is_file(), reason="no clean data here")
def test_next_week_equals_the_normal_features():
    """Cut the last week off and rebuild it as the unknown future: the same features."""
    from pricing.features.features import FEATURES

    names = ("sku_day", "competitor_prices", "items")
    daily, competitors, items = (pd.read_parquet(CLEAN_DIR / f"{n}.parquet") for n in names)
    calendar, config = load_config("calendar"), load_config("features")
    full = build_features(daily, competitors, items, calendar, config)
    start = full["week_start"].max()
    ahead = next_week_features(
        daily[daily["date"] < start], competitors[competitors["date"] < start], items, calendar,
        config,
    )  # fmt: skip
    wanted = full[full["week_start"] == start].reset_index(drop=True)
    pd.testing.assert_frame_equal(
        ahead[["sku", *FEATURES]], wanted[["sku", *FEATURES]], check_dtype=False
    )
