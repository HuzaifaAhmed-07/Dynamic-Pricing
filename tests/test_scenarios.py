"""The wrong-assumption shops differ from the normal one only where they should."""

import numpy as np
import pandas as pd
import pytest

from pricing.config import load_config
from pricing.evaluate.pricing import make_world, true_demand
from pricing.evaluate.scenarios import compare_scenarios
from pricing.simulate.world import CHANNELS, price_effect

SCENARIOS = load_config("scenarios")
START = pd.Timestamp("2026-10-27")


@pytest.fixture(scope="module")
def worlds():
    return {name: make_world(1, SCENARIOS[name]) for name in "ABC"}


def test_scenario_a_is_the_normal_simulator(worlds):
    normal = make_world(1)
    for channel in CHANNELS:
        np.testing.assert_array_equal(worlds["A"].expected[channel], normal.expected[channel])
        np.testing.assert_array_equal(worlds["A"].demand[channel], normal.demand[channel])


def test_wrong_markups_move_only_the_cost(worlds):
    a, b = worlds["A"].products, worlds["B"].products
    ratio = (b["reference_price"] / b["final_cost"]) / (a["reference_price"] / a["final_cost"])
    assert ratio.to_numpy() == pytest.approx(1 + b["markup_error"].to_numpy())
    errors = b.groupby("category")["markup_error"]
    assert errors.nunique().eq(1).all()
    assert errors.first().nunique() == 8
    assert b["markup_error"].abs().max() <= 0.30
    assert (a["elasticity"] == b["elasticity"]).all()
    np.testing.assert_array_equal(worlds["A"].reference, worlds["B"].reference)
    # Prices are the same wherever the cost floor does not hold them up.
    floor = load_config("simulator")["prices"]["minimum_markup"]
    free = np.maximum(worlds["A"].cost, worlds["B"].cost) * floor * 1.02 < worlds["A"].price
    np.testing.assert_array_equal(worlds["A"].price[free], worlds["B"].price[free])


def test_the_straight_line_by_hand():
    rule = {k: v for k, v in SCENARIOS["C"].items() if k != "label"}
    found = price_effect(np.array([0.9, 1.0, 1.1, 1.5]), -3.0, rule)
    assert found == pytest.approx([1.3, 1.0, 0.7, 0.01])
    step = 1e-6  # same slope as the constant-elasticity curve at the market price
    slope = (price_effect(np.array([1 + step]), -3.0, rule)[0] - 1) / step
    assert slope == pytest.approx(-3.0, abs=1e-4)


def test_straight_line_changes_demand_but_not_prices_or_costs(worlds):
    np.testing.assert_array_equal(worlds["A"].price, worlds["C"].price)
    np.testing.assert_array_equal(worlds["A"].cost, worlds["C"].cost)
    assert not np.allclose(worlds["A"].expected["online"], worlds["C"].expected["online"])


@pytest.mark.parametrize("name", ["A", "B", "C"])
def test_true_demand_follows_the_scenario(name, worlds):
    """At the listed price nothing changes; elsewhere units follow the scenario's own curve."""
    world, first = worlds[name], worlds[name].days.get_loc(START)
    truth, elasticity = true_demand(world), world.products["elasticity"]
    factor = truth.simulator["demand"]["channel_elasticity_factor"]
    week = world.price[first : first + 7]
    cheapest = np.nanmin(np.stack(list(world.competitors.values())), axis=0)[first : first + 7]
    checked = 0
    for i in np.flatnonzero((week == week[0]).all(axis=0)):
        price, sku = week[0, i], world.products["sku"].iloc[i]
        base = sum(world.expected[c][first : first + 7, i].sum() for c in CHANNELS)
        lower = price * 0.95
        units = truth.week(sku, START, [price, lower])["units"]
        assert units[0] == pytest.approx(base)
        if (price > 1.1 * cheapest[:, i]).any():
            continue
        market = world.reference[first : first + 7, i]
        expected = 0
        for c in CHANNELS:
            old, new = (
                price_effect(p / market, elasticity.iloc[i] * factor[c], world.scenario)
                for p in (price, lower)
            )
            expected += (world.expected[c][first : first + 7, i] * new / old).sum()
        assert units[1] == pytest.approx(expected)
        checked += 1
    assert checked > 10


def test_wins_are_counted_per_seed():
    def shop(engine: float, cost_plus: float) -> pd.DataFrame:
        profit = {"keep": 100, "cost_plus": cost_plus, "forest_sweep": 90, "engine": engine,
                  "engine_carry_forward": 100, "perfect": 130}  # fmt: skip
        return pd.DataFrame(
            {"method": list(profit), "profit": list(profit.values()), "revenue": 1.0, "units": 1.0,
             "category": "mice", "changed": True, "price": 1.0, "current_price": 2.0,
             "profit_kept": 100.0, "active_limits": "", "limit_broken": False}
        )  # fmt: skip

    table = compare_scenarios({"B": {1: shop(110, 105), 2: shop(95, 105)}})["wrong_assumptions"]
    found = table.set_index("method")
    assert found.loc["cost_plus", "engine_better_in_seeds"] == 1
    assert found.loc["forest_sweep", "engine_better_in_seeds"] == 2
    assert found.loc["engine", "seeds_with_a_loss"] == 1
    assert found["note"].eq("designed after seeing the Phase 5 result").all()
