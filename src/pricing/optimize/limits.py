"""Which prices the shop may charge. Every pricing method uses these same limits."""

from collections.abc import Mapping
from typing import Any

import numpy as np

TOLERANCE = 1e-9
LIMITS = {
    "minimum_margin": "minimum margin",
    "maximum_change": "maximum change per update",
    "competitor_gap": "maximum gap from the median competitor",
    "stock_cover": "no price cut on low or unknown stock",
    "price_history": "range of prices seen before",
}


def candidate_prices(current: float, width: float, rounding: Mapping[str, float]) -> np.ndarray:
    """Rounded prices around the current one: to Rs. 10, or Rs. 50 above Rs. 5,000."""
    low, high = current * (1 - width), current * (1 + width)
    parts = []
    for step, start, end in (
        (rounding["step"], low, min(high, rounding["large_above"])),
        (rounding["large_step"], max(low, rounding["large_above"] + TOLERANCE), high),
    ):
        first, last = np.ceil(start / step - TOLERANCE), np.floor(end / step + TOLERANCE)
        parts.append(np.arange(max(first, 1), last + 1) * step)
    return np.unique(np.concatenate(parts))


def limit_checks(
    prices: np.ndarray, item: Mapping[str, Any], limits: Mapping[str, float]
) -> dict[str, np.ndarray]:
    """For each limit, which prices respect it."""
    prices = np.asarray(prices, dtype=float)
    current, everywhere = item["price"], np.ones(len(prices), dtype=bool)
    checks = {
        "minimum_margin": (prices - item["unit_cost"]) / prices
        >= limits["minimum_margin"] - TOLERANCE,
        "maximum_change": np.abs(prices / current - 1) <= limits["maximum_change"] + TOLERANCE,
        "competitor_gap": everywhere,
        "stock_cover": everywhere,
        "price_history": (prices >= item["lowest_seen"] - TOLERANCE)
        & (prices <= item["highest_seen"] + TOLERANCE),
    }
    if item["n_stores"] > 0:  # with one competitor, the median is that competitor's price
        gap = np.abs(prices / item["competitor_price"] - 1)
        checks["competitor_gap"] = gap <= limits["maximum_competitor_gap"] + TOLERANCE
    if low_stock(item, limits):
        checks["stock_cover"] = prices >= current - TOLERANCE
    return checks


def low_stock(item: Mapping[str, Any], limits: Mapping[str, float]) -> bool:
    """Stock below the forecast demand of the next days. An unknown count is treated as low."""
    if not item["stock_known"]:
        return True
    return item["stock"] < item["units_per_week"] / 7 * limits["minimum_cover_days"]


def best_allowed(
    score: np.ndarray, checks: Mapping[str, np.ndarray], now: float = -np.inf
) -> tuple[int | None, list[str]]:
    """Position of the best allowed price, and the limits that stopped a better one.

    `now` is the score of the current price: a blocked price only counts if it is better than that
    too. Named are the limits whose removal alone would allow a better price. If only several limits
    together block it, all limits that block the very best price are named.
    """

    def best(allowed: np.ndarray) -> int | None:
        return int(np.where(allowed, score, -np.inf).argmax()) if allowed.any() else None

    def allowed_without(skip: str | None) -> np.ndarray:
        kept = [passed for name, passed in checks.items() if name != skip]
        return np.logical_and.reduce(kept) if kept else np.ones(len(score), dtype=bool)

    chosen = best(allowed_without(None))
    reference = max(now, -np.inf if chosen is None else score[chosen]) + TOLERANCE
    active = []
    for name in checks:
        other = best(allowed_without(name))
        if other is not None and score[other] > reference:
            active.append(name)
    top = int(score.argmax())
    if not active and score[top] > reference:
        active = [name for name, passed in checks.items() if not passed[top]]
    return chosen, active
