"""The price engine on made-up products, and the Phase 5 gate: no limit is ever broken."""

import numpy as np
import pandas as pd
import pytest

from pricing.config import load_config
from pricing.evaluate.pricing import count_holds, simple_choice
from pricing.optimize.engine import HOLD_REASONS, recommend
from pricing.optimize.inputs import delivered_shares, usual_markups
from pricing.optimize.limits import LIMITS, best_allowed, candidate_prices, limit_checks

RULES = load_config("optimize")
ROUNDING = RULES["rounding"]


def item(**changes) -> dict:
    """A product far from every limit."""
    base = {
        "sku": "a", "category": "mice", "price": 3000.0, "unit_cost": 2100.0, "n_stores": 2,
        "competitor_price": 3000.0, "open_days": 7, "units_per_week": 3.0, "stock": 50.0,
        "stock_known": True, "lowest_seen": 1000.0, "highest_seen": 9000.0, "delivered_share": 0.9,
        "price_changes": 25, "elasticity": -3.4, "elasticity_high": -2.5, "excluded_reason": "",
    }  # fmt: skip
    return base | changes


def random_item(rng: np.random.Generator) -> dict:
    price = float(np.exp(rng.uniform(np.log(100), np.log(200_000))))
    if rng.random() < 0.3:
        price = rng.uniform(4400, 5700)  # around the rounding border
    price = round(price / 10) * 10
    seen = np.sort(price * rng.uniform(0.7, 1.4, 2))
    return item(
        price=float(price), unit_cost=price * rng.uniform(0.4, 1.1),
        n_stores=int(rng.integers(0, 4)), competitor_price=price * rng.uniform(0.6, 1.6),
        units_per_week=rng.gamma(1, 3), stock=float(rng.integers(0, 30)),
        stock_known=bool(rng.random() < 0.9), lowest_seen=min(seen[0], price),
        highest_seen=max(seen[1], price), elasticity=rng.uniform(-6, -0.5),
        elasticity_high=rng.uniform(-3, -0.9), price_changes=int(rng.integers(5, 40)),
        open_days=int(rng.integers(4, 8)),
    )  # fmt: skip


def broken_limits(x: dict, new: float) -> list[str]:
    """Written again from the plan, without the engine's own code."""
    limits, broken = RULES["limits"], []
    if (new - x["unit_cost"]) / new < 0.10 - 1e-9:
        broken.append("margin")
    if not 0.9 * x["price"] - 1e-6 <= new <= 1.1 * x["price"] + 1e-6:
        broken.append("change")
    median = x["competitor_price"]
    if x["n_stores"] and not 0.85 * median - 1e-6 <= new <= 1.15 * median + 1e-6:
        broken.append("gap")
    short = not x["stock_known"] or x["stock"] < x["units_per_week"]
    if short and new < x["price"]:
        broken.append("stock")
    if not x["lowest_seen"] - 1e-6 <= new <= x["highest_seen"] + 1e-6:
        broken.append("history")
    if new % (50 if new > 5000 else 10):
        broken.append("rounding")
    assert limits["minimum_cover_days"] == 7
    return broken


def test_gate_no_limit_is_ever_broken():
    rng, changed = np.random.default_rng(42), 0
    for objective in ("profit", "revenue"):
        rules = {**RULES, "objective": objective}
        for _ in range(5000):
            x = random_item(rng)
            found = recommend(x, rules)
            if found["action"] == "HOLD":
                assert found["new_price"] == x["price"]
                assert found["hold_reason"] in HOLD_REASONS
                continue
            changed += 1
            assert not broken_limits(x, found["new_price"]), (x, found)
            assert found["expected_gain"] >= RULES["hold"]["minimum_gain"]
            assert x["elasticity_high"] < -1
            assert x["price_changes"] >= 10
    assert changed > 1000


@pytest.mark.parametrize("elasticity", [-2.0, -2.5, -3.4, -4.0])
def test_known_best_price_is_found(elasticity):
    """Without limits the best price is cost x e / (1 + e)."""
    loose = {**RULES, "search_width": 0.9, "limits": {
        "minimum_margin": 0, "maximum_change": 0.9, "maximum_competitor_gap": 9,
        "minimum_cover_days": 0}}  # fmt: skip
    found = recommend(item(elasticity=elasticity, unit_cost=2000.0), loose)
    assert found["new_price"] == pytest.approx(2000 * elasticity / (1 + elasticity), abs=5)


def test_revenue_objective_always_wants_a_lower_price():
    """Finding 1 of the plan: with elastic demand, revenue says cut, whatever the margin."""
    found = recommend(item(), {**RULES, "objective": "revenue"})
    assert found["new_price"] == 2700


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"excluded_reason": "supply price shock"}, "excluded"),
        ({"unit_cost": np.nan}, "missing_inputs"),
        ({"elasticity_high": -0.99}, "weak_elasticity"),
        ({"elasticity_high": np.nan}, "weak_elasticity"),
        ({"price_changes": 9}, "few_price_changes"),
        ({"competitor_price": 1500.0}, "no_allowed_price"),
        ({"unit_cost": 2100.0, "elasticity": -10 / 3}, "small_gain"),
    ],
)
def test_hold_rules(changes, reason):
    found = recommend(item(**changes), RULES)
    assert (found["action"], found["hold_reason"]) == ("HOLD", reason)
    assert found["new_price"] == 3000
    text = changes.get("excluded_reason") or HOLD_REASONS[reason]
    assert text in found["reason"]


@pytest.mark.parametrize(
    ("changes", "limit"),
    [
        ({"elasticity": -2.0}, "maximum_change"),
        ({"competitor_price": 2700.0, "elasticity": -2.5}, "competitor_gap"),
        ({"highest_seen": 3100.0, "elasticity": -2.5}, "price_history"),
        ({"stock": 1.0, "elasticity": -6.0}, "stock_cover"),
        ({"stock_known": False, "elasticity": -6.0}, "stock_cover"),
        ({"unit_cost": 2650.0, "elasticity": -30.0, "elasticity_high": -9.0}, "minimum_margin"),
    ],
)
def test_the_active_limit_is_named(changes, limit):
    found = recommend(item(**changes), RULES)
    assert limit in found["active_limits"]
    assert LIMITS[limit] in found["reason"]


def test_no_competitor_skips_the_limit_and_says_so():
    found = recommend(item(n_stores=0, competitor_price=np.nan, elasticity=-2.5), RULES)
    assert found["action"] == "CHANGE"
    assert "No competitor price" in found["reason"]


def test_the_forecast_level_changes_rupees_but_not_the_price():
    low, high = (recommend(item(elasticity=-2.5, units_per_week=u), RULES) for u in (2.0, 4.0))
    assert low["new_price"] == high["new_price"]
    assert low["expected_gain"] == pytest.approx(high["expected_gain"])
    assert high["expected_profit_new"] == pytest.approx(2 * low["expected_profit_new"])


def test_a_price_outside_a_limit_is_moved_back_or_noted():
    dear = recommend(item(price=3500.0, elasticity=-3.4), RULES)
    assert dear["broken_now"] == ["competitor_gap"]
    assert dear["new_price"] <= 3450
    stuck = recommend(item(price=5000.0, elasticity=-3.4), RULES)
    assert stuck["hold_reason"] == "no_allowed_price"
    assert "already outside" in stuck["reason"]


def test_prices_are_rounded_like_a_local_shop():
    prices = candidate_prices(5000.0, 0.10, ROUNDING)
    assert prices.min() == 4500
    assert prices.max() == 5500
    assert set(np.diff(prices[prices <= 5000])) == {10}
    assert set(np.diff(prices[prices >= 5000])) == {50}


def test_best_allowed_by_hand():
    score = np.array([1.0, 5.0, 9.0])
    checks = {"a": np.array([True, True, False]), "b": np.array([True, True, True])}
    assert best_allowed(score, checks) == (1, ["a"])
    assert best_allowed(score, {"a": np.zeros(3, dtype=bool)}) == (None, ["a"])


def test_two_limits_together_are_both_named():
    score, same = np.array([1.0, 5.0, 9.0]), np.array([True, True, False])
    assert best_allowed(score, {"a": same, "b": same}) == (1, ["a", "b"])


def test_a_blocked_price_worse_than_today_is_not_called_better():
    score, checks = np.array([1.0, 5.0]), {"a": np.array([True, False])}
    assert best_allowed(score, checks, now=3.0) == (0, ["a"])
    assert best_allowed(score, checks, now=6.0) == (0, [])


def test_every_other_method_respects_the_limits_too():
    """Cost plus, forest sweep and perfect knowledge all choose with `simple_choice`."""
    rng, changed = np.random.default_rng(1), 0
    for _ in range(3000):
        x = random_item(rng)
        grid = candidate_prices(x["price"], RULES["search_width"], ROUNDING)
        checks = limit_checks(grid, x, RULES["limits"])
        price, _, _ = simple_choice(rng.normal(size=len(grid)), 0.0, grid, checks, None)
        if price is not None:
            changed += 1
            assert not broken_limits(x, price)
    assert changed > 1000


def test_delivered_share_and_markup():
    daily = pd.DataFrame(
        {"category": ["mice"], "units_counter": [60.0], "units_online": [40.0],
         "units_returned_counter": [0.0], "units_cancelled_online": [6.0],
         "units_refused_or_returned_online": [2.0]}
    )  # fmt: skip
    assert delivered_shares(daily)["mice"] == pytest.approx(0.6 + 0.4 * 0.8)
    table = pd.DataFrame(
        {"category": "mice", "price": [120.0, 130.0, 140.0, 900.0], "unit_cost": 100.0,
         "is_test": [False, False, False, True]}
    )  # fmt: skip
    assert usual_markups(table)["mice"] == pytest.approx(1.3)


def test_holds_are_counted_per_product_and_seed():
    rows = [("a", 1, True, ""), ("a", 1, False, "small_gain"), ("b", 1, False, "excluded"),
            ("b", 1, False, "excluded"), ("b", 2, False, "excluded")]  # fmt: skip
    table = pd.DataFrame(rows, columns=["sku", "seed", "changed", "hold_reason"])
    found = count_holds(table.assign(method="engine"), "x").set_index("outcome")
    assert found.loc["excluded", ["decisions", "products_in_some_week"]].tolist() == [3, 2]
    assert found["products_in_every_week"].to_dict() == {
        "excluded": 2, "price changed": 0, "small_gain": 0,
    }  # fmt: skip


def test_limits_treat_every_method_alike():
    x = item(stock=0.0)
    checks = limit_checks(np.array([2990.0, 3000.0, 3010.0]), x, RULES["limits"])
    assert set(checks) == set(LIMITS)
    assert checks["stock_cover"].tolist() == [False, True, True]
