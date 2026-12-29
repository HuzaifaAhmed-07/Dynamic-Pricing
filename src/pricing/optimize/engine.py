"""Recommend a price: base forecast x price effect, inside the limits, or HOLD.

Demand at a new price = forecast at the current price x (new / current) ^ elasticity.
"""

from collections.abc import Mapping
from typing import Any

import numpy as np

from pricing.optimize.limits import LIMITS, best_allowed, candidate_prices, limit_checks

HOLD_REASONS = {
    "excluded": "this category is not priced",
    "missing_inputs": "price, cost or price history is not known",
    "weak_elasticity": "the effect of price is too uncertain in this category",
    "few_price_changes": "too few price changes seen for this product",
    "no_allowed_price": "no price satisfies all limits",
    "small_gain": "the expected gain is too small",
}
NEEDED = ("price", "unit_cost", "lowest_seen", "highest_seen", "units_per_week")


def value(prices, item: Mapping[str, Any], objective: str) -> np.ndarray:
    """Expected profit or revenue per unit sold today, after orders that fall through."""
    prices = np.asarray(prices, dtype=float)
    demand = (prices / item["price"]) ** item["elasticity"]
    earned = prices - item["unit_cost"] if objective == "profit" else prices
    return earned * demand * item["delivered_share"]


def relative_gain(new: float, old: float) -> float:
    return (new - old) / max(abs(old), 1e-12)


def money(price: float) -> str:
    return f"Rs. {price:,.0f}"


def hold_before_search(item: Mapping[str, Any], rules: Mapping[str, Any]) -> str | None:
    """HOLD rules that do not depend on the new price."""
    if item["excluded_reason"]:
        return "excluded"
    if any(not np.isfinite(item[name]) for name in NEEDED):
        return "missing_inputs"
    if not item["elasticity_high"] < rules["hold"]["highest_elasticity"]:
        return "weak_elasticity"
    if item["price_changes"] < rules["hold"]["minimum_price_changes"]:
        return "few_price_changes"
    return None


def explain(result: dict, item: Mapping[str, Any], objective: str) -> str:
    """One or two plain sentences for the shopkeeper."""
    names = " and ".join(LIMITS[name] for name in result["active_limits"])
    if result["action"] == "HOLD":
        text = item["excluded_reason"] or HOLD_REASONS[result["hold_reason"]]
        text = f"Keep {money(item['price'])}: {text}."
        if names:
            text += f" A better price was blocked by: {names}."
        if result["broken_now"]:
            broken = " and ".join(LIMITS[name] for name in result["broken_now"])
            text += f" Note: the current price is already outside: {broken}."
    else:
        change, demand = result["price_change"], result["demand_change"]
        why = (
            "more sales should outweigh the smaller margin"
            if change < 0
            else "a larger margin should outweigh the lost sales"
        )
        if objective == "revenue":  # more revenue can mean less profit, so say what happens to it
            now, new = value([item["price"], result["new_price"]], item, "profit")
            profit = relative_gain(new, now)
            effect = (
                f"but profit should fall by {-profit:.0%}"
                if profit < 0
                else f"and profit should rise by {profit:.0%}"
            )
            why = f"revenue should rise by {result['expected_gain']:.0%}, {effect}"
        text = (
            f"{'Lower' if change < 0 else 'Raise'} by {abs(change):.1%} to "
            f"{money(result['new_price'])}: demand should {'rise' if demand > 0 else 'fall'} by "
            f"{abs(demand):.0%}, and {why}."
        )
        if names:
            text += f" Stopped by: {names}."
    if not item["excluded_reason"] and item["n_stores"] == 0:
        text += " No competitor price is known, so that limit was skipped."
    return text


def recommend(item: Mapping[str, Any], rules: Mapping[str, Any]) -> dict[str, Any]:
    """Price recommendation for one product and the coming week."""
    result: dict[str, Any] = {
        "action": "HOLD", "new_price": item["price"], "price_change": 0.0, "demand_change": 0.0,
        "expected_gain": 0.0, "hold_reason": hold_before_search(item, rules),
        "active_limits": [], "broken_now": [],
    }  # fmt: skip
    objective = rules["objective"]
    if result["hold_reason"] is None:
        now = limit_checks(np.array([item["price"]]), item, rules["limits"])
        result["broken_now"] = [name for name, passed in now.items() if not passed[0]]
        prices = candidate_prices(item["price"], rules["search_width"], rules["rounding"])
        score = value(prices, item, objective)
        base = float(value([item["price"]], item, objective)[0])
        chosen, result["active_limits"] = best_allowed(
            score, limit_checks(prices, item, rules["limits"]), base
        )
        if chosen is None:
            result["hold_reason"] = "no_allowed_price"
        elif relative_gain(score[chosen], base) < rules["hold"]["minimum_gain"]:
            result["hold_reason"] = "small_gain"
        else:
            change = prices[chosen] / item["price"]
            result |= {
                "action": "CHANGE",
                "new_price": float(prices[chosen]),
                "price_change": change - 1,
                "demand_change": change ** item["elasticity"] - 1,
                "expected_gain": relative_gain(score[chosen], base),
            }
    units = item["units_per_week"] * item["open_days"] / 7
    margin = item["price"] - item["unit_cost"]
    result["expected_units_now"] = units
    # Rupees depend on the forecast level, which ran too high; the percentage does not.
    result["expected_profit_now"] = units * margin * item["delivered_share"]
    new_units = units * (1 + result["demand_change"])
    result["expected_profit_new"] = (
        new_units * (result["new_price"] - item["unit_cost"]) * item["delivered_share"]
    )
    result["reason"] = explain(result, item, objective)
    return result
