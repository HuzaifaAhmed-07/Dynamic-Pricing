"""The true world: seasons, prices, costs, competitors and demand.

Arrays have one row per day and one column per product, in the order of the product list.
"""

from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from pricing.simulate.products import PRICE_COLUMNS
from pricing.simulate.rng import stream

CHANNELS = ("counter", "online")
WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


@dataclass(frozen=True)
class World:
    """Everything that is true before the shop starts selling."""

    days: pd.DatetimeIndex
    products: pd.DataFrame  # with true elasticity, reference price, mis-pricing
    closed: np.ndarray  # days
    sale_day: np.ndarray  # days
    cost: np.ndarray
    price: np.ndarray  # the shop's listed rate
    reference: np.ndarray  # the market's usual price
    competitors: dict[str, np.ndarray]  # NaN when that store does not sell the product
    expected: dict[str, np.ndarray]  # mean units ordered, per channel
    demand: dict[str, np.ndarray]  # units ordered, before stock limits
    scenario: dict = field(default_factory=dict)  # wrong-assumption check; empty = the real shop


def price_effect(ratio: np.ndarray, slope, scenario: dict) -> np.ndarray:
    """Demand at price / market price = `ratio`, compared with demand at the market price."""
    if scenario.get("demand_curve") == "straight_line":
        return np.maximum(1 + slope * (ratio - 1), scenario["lowest_demand"])
    return ratio**slope


def with_wrong_markups(products: pd.DataFrame, rule: dict, seed: int) -> pd.DataFrame:
    """Move every cost so that the category's usual price / cost is off by a random share."""
    names = sorted(products["category"].unique())
    draws = stream(seed, "scenario markup").normal(0, rule["sd"], len(names))
    error = pd.Series(np.clip(draws, -rule["limit"], rule["limit"]), index=names)
    error = products["category"].map(error)
    return products.assign(final_cost=products["final_cost"] / (1 + error), markup_error=error)


def local_rounding(price: np.ndarray) -> np.ndarray:
    """To Rs. 10, or Rs. 50 above Rs. 5,000."""
    step = np.where(price > 5000, 50, 10)
    return np.round(price / step) * step


def lagged(values: np.ndarray, days: int) -> np.ndarray:
    """Values from `days` earlier; the first value is repeated at the start."""
    return values[np.maximum(np.arange(len(values)) - days, 0)]


def month_factors(config: dict[str, Any], kaggle_months: dict[int, float]) -> dict[str, dict]:
    """Month factor per channel. The interview's Aug-Sep peak overrides Kaggle."""
    season = config["season"]
    peak = {m: season["peak_factor"] for m in season["peak_months"]}
    others = [m for m in range(1, 13) if m not in peak]
    usual = np.mean([kaggle_months[m] for m in others])
    strength = season["online_month_strength"]
    online = {m: 1 + strength * (kaggle_months[m] / usual - 1) for m in others}
    return {"counter": {m: 1.0 for m in others} | peak, "online": online | peak}


def eid_factor(days: pd.DatetimeIndex, eids: list, closed: np.ndarray, rule: dict, category: str):
    """Extra demand before Eid, and after the shop opens again."""
    factor = np.ones(len(days))
    before = rule["before"].get(category, rule["before"]["default"])
    after = rule["after"].get(category, rule["after"]["default"])
    for eid in pd.to_datetime(eids):
        gap = (days - eid).days.to_numpy()
        reopened = gap[(gap >= 0) & ~closed].min(initial=len(days))
        factor[(gap >= -rule["days_before"]) & (gap < 0)] = before
        factor[(gap >= reopened) & (gap < reopened + rule["days_after"])] = after
    return factor


def season_factors(
    days: pd.DatetimeIndex, config: dict, calendar: dict, calibration: dict
) -> dict[str, dict[str, np.ndarray]]:
    """Calendar effect on demand per channel and category, zero on closed days."""
    season, events = config["season"], calendar["events"]
    closed = days.isin(pd.to_datetime(calendar["closed_days"]))
    sale = days.isin(pd.to_datetime(calendar["online_sale_days"]))
    weekday = {
        "counter": season["weekday_counter"],
        "online": calibration["weekday_factors"]["value"],
    }
    months = month_factors(config, calibration["month_factors"]["value"])

    shared = np.ones(len(days))
    shared[days.day <= season["salary_days"]["last_day"]] *= season["salary_days"]["factor"]
    wedding = season["wedding_months"]
    shared[days.month.isin(wedding["months"])] *= wedding["factor"]
    ramadan = np.zeros(len(days), dtype=bool)
    for start, end in zip(events["ramadan_start"], events["eid_ul_fitr"], strict=True):
        ramadan |= (days >= pd.Timestamp(start)) & (days < pd.Timestamp(end))

    result: dict[str, dict[str, np.ndarray]] = {}
    for channel in CHANNELS:
        factor = shared * [weekday[channel][WEEKDAYS[d]] for d in days.day_of_week]
        factor = factor * [months[channel][m] for m in days.month]
        factor[ramadan] *= season["ramadan_factor"][channel]
        if channel == "online":
            factor[sale] *= season["online_sale_day_factor"]
        factor[closed] = 0
        result[channel] = {}
        for category in config["categories"]:
            own = eid_factor(
                days,
                events["eid_ul_fitr"] + events["eid_ul_adha"],
                closed,
                season["eid"],
                category,
            )
            summer = season["category_months"].get(category)
            if summer:
                own[days.month.isin(summer["months"])] *= summer["factor"]
            result[channel][category] = factor * own
    return result


def cost_index(days: pd.DatetimeIndex, config: dict, seed: int) -> dict[str, np.ndarray]:
    """Cost of each category compared with the first day."""
    rng, rule = stream(seed, "cost"), config["prices"]["cost_steps"]
    general = np.ones(len(days))
    for day in np.sort(rng.choice(np.arange(30, len(days) - 30), rule["count"], replace=False)):
        general[day:] *= 1 + rng.uniform(*rule["size"])
    shock = config["supply_shock"]
    start, end = pd.Timestamp(shock["start_date"]), pd.Timestamp(shock["end_date"])
    # New stock arrives at a new price about every two weeks.
    progress = np.clip((days - start).days.to_numpy() // 14 * 14 / ((end - start).days - 13), 0, 1)
    return {
        category: general * shock["final_cost_multiplier"].get(category, 1.0) ** progress
        for category in config["categories"]
    }


def price_path(
    level: np.ndarray, change_days: list[int], sd: float, rng: np.random.Generator
) -> np.ndarray:
    """Follow `level` in steps: a new price every few weeks, a little above or below it."""
    path = np.empty(len(level))
    day = 0
    first = int(rng.integers(1, change_days[1] + 1))
    while day < len(level):
        until = day + (first if day == 0 else int(rng.integers(change_days[0], change_days[1] + 1)))
        path[day:until] = level[day] * np.exp(np.clip(rng.normal(0, sd), -2.5 * sd, 2.5 * sd))
        day = until
    return path


def slow_trend(days: int, memory: float, sd: float, rng: np.random.Generator) -> np.ndarray:
    """A slow random drift of log demand, moving once a week."""
    weeks = days // 7 + 1
    level = np.zeros(weeks)
    level[0] = rng.normal(0, sd / np.sqrt(1 - memory**2))
    for week in range(1, weeks):
        level[week] = memory * level[week - 1] + rng.normal(0, sd)
    return np.repeat(level, 7)[:days]


def true_products(products: pd.DataFrame, config: dict, seed: int) -> pd.DataFrame:
    """Add the hidden values of each product."""
    rng, demand = stream(seed, "true products"), config["demand"]
    count = len(products)
    mean = products["category"].map({c: v["elasticity"] for c, v in config["categories"].items()})
    elasticity = np.minimum(mean + rng.normal(0, demand["sku_elasticity_sd"], count), -1.2)
    wrong = config["prices"]["mispricing"]
    error = np.clip(rng.normal(0, wrong["sd"], count), -wrong["limit"], wrong["limit"])
    reference = np.exp(np.log(products[PRICE_COLUMNS]).mean(axis=1))  # today's market price
    typical = reference.groupby(products["category"]).transform("median")
    popularity = np.exp(rng.normal(0, demand["popularity_sd"], count))
    popularity = popularity * (reference / typical) ** demand["popularity_price_power"]
    return products.assign(
        elasticity=elasticity,
        reference_price=reference,
        final_cost=reference * (1 + 1 / elasticity),  # matching margin = 1 / |elasticity|
        mispricing=error,
        popularity=popularity,
    )


def outcome_rates(config: dict, calibration: dict, sale_day: np.ndarray) -> dict[str, np.ndarray]:
    """Chance per day that an online order is cancelled, or refused or returned."""
    online = config["order_outcome_rates"]["online"]
    cancelled = calibration[online["cancelled"]]["value"]
    return {
        "cancelled": np.where(sale_day, cancelled["sale_days"], cancelled["normal_days"]),
        "refused_or_returned": np.full(len(sale_day), online["refused_or_returned"]),
    }


def build_world(
    products: pd.DataFrame, settings: dict, config: dict, calendar: dict, calibration: dict,
    seed: int, scenario: dict | None = None,
) -> World:  # fmt: skip
    """Simulate two years of prices and demand. `scenario` is for the wrong-assumption check."""
    scenario = scenario or {}
    period = settings["simulation"]
    days = pd.date_range(period["start_date"], period["end_date"])
    closed = days.isin(pd.to_datetime(calendar["closed_days"]))
    sale_day = days.isin(pd.to_datetime(calendar["online_sale_days"]))
    products = true_products(products, config, seed)
    if "markup_error" in scenario:
        products = with_wrong_markups(products, scenario["markup_error"], seed)
    rules, demand_rules = config["prices"], config["demand"]
    shape = (len(days), len(products))

    index = cost_index(days, config, seed)
    eids = calendar["events"]["eid_ul_fitr"] + calendar["events"]["eid_ul_adha"]
    cost, price, reference = np.empty(shape), np.empty(shape), np.empty(shape)
    competitors = {name: np.full(shape, np.nan) for name in config["competitors"]}
    for i, product in enumerate(products.itertuples()):
        own = index[product.category]
        market = lagged(own, rules["market_lag_days"]) / own[-1]
        cost[:, i] = np.round(product.final_cost * own / own[-1])
        reference[:, i] = product.reference_price * market

        rng = stream(seed, "shop price", i)
        level = product.reference_price * np.exp(product.mispricing)
        level = level * lagged(own, rules["shop_lag_days"]) / own[-1]
        path = price_path(level, rules["shop_change_days"], rules["shop_deviation_sd"], rng)
        for eid in pd.to_datetime(eids):
            gap = (days - eid).days
            before = (gap >= -config["season"]["eid"]["days_before"]) & (gap < 0)
            path[before] *= 1 + rng.uniform(*rules["eid_rise"])
        price[:, i] = local_rounding(np.maximum(path, cost[:, i] * rules["minimum_markup"]))

        for number, (name, store) in enumerate(config["competitors"].items()):
            today = getattr(product, f"{store}_price")
            if np.isnan(today):
                continue
            rng = stream(seed, "competitor price", i, number)
            path = price_path(
                today * market,
                rules["competitor_change_days"],
                rules["competitor_deviation_sd"],
                rng,
            )
            competitors[name][:, i] = local_rounding(path)

    expected = expected_demand(
        days, products, price, reference, competitors, config, calendar, calibration, seed,
        scenario,
    )  # fmt: skip
    rng = stream(seed, "demand")
    size = demand_rules["dispersion"]
    # One good or bad day for both channels: gamma x Poisson = negative binomial.
    luck = rng.gamma(size, 1 / size, shape)
    demand = {channel: rng.poisson(expected[channel] * luck) for channel in CHANNELS}
    return World(
        days, products, closed, sale_day, cost, price, reference, competitors, expected, demand,
        scenario,
    )  # fmt: skip


def expected_demand(
    days,
    products,
    price,
    reference,
    competitors,
    config,
    calendar,
    calibration,
    seed,
    scenario=None,
) -> dict[str, np.ndarray]:
    """Mean units ordered per day, product and channel."""
    rules = config["demand"]
    stacked = np.stack(list(competitors.values()))
    middle, cheapest = np.nanmedian(stacked, axis=0), np.nanmin(stacked, axis=0)
    market = (reference / reference[0]) ** config["supply_shock"]["market_price_elasticity"]
    market *= (middle / reference) ** rules["competitor_elasticity"]
    too_dear = np.maximum(price / (rules["dear_gap"] * cheapest), 1)
    market *= too_dear ** rules["dear_extra_elasticity"]

    trend_rule = rules["trend"]
    category_trend = {
        category: slow_trend(
            len(days), trend_rule["weekly_memory"], trend_rule["category_weekly_sd"],
            stream(seed, "category trend", number),
        )
        for number, category in enumerate(config["categories"])
    }  # fmt: skip
    for follower, leader in rules["category_trend_follows"].items():
        category_trend[follower] = category_trend[leader]
    for i, category in enumerate(products["category"]):
        own = slow_trend(
            len(days), trend_rule["weekly_memory"], trend_rule["weekly_sd"],
            stream(seed, "product trend", i),
        )  # fmt: skip
        market[:, i] *= np.exp(own + category_trend[category]) * products["popularity"].iloc[i]

    season = season_factors(days, config, calendar, calibration)
    sale_day = days.isin(pd.to_datetime(calendar["online_sale_days"]))
    lost = sum(outcome_rates(config, calibration, sale_day).values())
    completed = {
        "counter": np.full(len(days), 1 - config["order_outcome_rates"]["counter"]["returned"]),
        "online": 1 - lost,
    }
    share = {"counter": config["counter_share"], "online": 1 - config["counter_share"]}
    expected = {}
    for channel in CHANNELS:
        slope = products["elasticity"].to_numpy() * rules["channel_elasticity_factor"][channel]
        units = market * price_effect(price / reference, slope, scenario or {})
        units = units * np.column_stack([season[channel][c] for c in products["category"]])
        # Set the level so that completed sales reach the shop's daily total and category shares.
        for category, wanted in config["categories"].items():
            columns = (products["category"] == category).to_numpy()
            target = config["items_per_day"] * len(days) * share[channel] * wanted["unit_share"]
            target /= 1 - rules["expected_stockout_loss"]
            units[:, columns] *= target / (units[:, columns] * completed[channel][:, None]).sum()
        expected[channel] = units
    return expected
