"""Saved outputs and the optimiser, for the API and the dashboard.

Both use only this module, so they can never give different answers. Nothing is trained here.
"""

import csv
import json
import math
from collections.abc import Mapping
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from pricing.config import load_config
from pricing.features.features import WEEK, known_competitors, week_starts
from pricing.optimize import INPUTS_FILE
from pricing.optimize.engine import recommend, relative_gain, value
from pricing.optimize.limits import candidate_prices, limit_checks
from pricing.paths import CLEAN_DIR, CONFIG_DIR, MODELS_DIR, RAW_DIR

ELASTICITY_FILE = MODELS_DIR / "elasticity_category.parquet"
METADATA_FILE = MODELS_DIR / "metadata.json"
METRICS_FILE = MODELS_DIR / "metrics.json"
LINKS_FILE = CONFIG_DIR / "product_links.csv"
DAILY_FILE = CLEAN_DIR / "sku_day.parquet"
COMPETITORS_FILE = CLEAN_DIR / "competitor_prices.parquet"
TILL_FILE = CLEAN_DIR / "pos_lines.parquet"
SCRAPED_DIR = RAW_DIR / "competitors" / "live"

LIMIT_RANGES: dict[str, tuple[float, float]] = {
    name: (low, high) for name, (low, high) in load_config("service")["limit_ranges"].items()
}
OBJECTIVES = ("profit", "revenue")
# The optimiser's short names, as the names a user sets. "price_history" cannot be set.
LIMIT_NAMES = {"competitor_gap": "maximum_competitor_gap", "stock_cover": "minimum_cover_days"}
SIMULATED = "Sales are simulated. Product models and scraped prices are real."


class UnknownProduct(LookupError):
    """No product has this SKU."""


class InvalidLimit(ValueError):
    """A limit has an unknown name or a value outside its allowed range."""


class NotReady(RuntimeError):
    """The pipeline has not produced the saved outputs yet."""


@dataclass(frozen=True)
class Saved:
    """Everything loaded from disk, once."""

    items: dict[str, dict[str, Any]]  # what the optimiser knows about each product, by SKU
    elasticities: dict[str, dict[str, Any]]  # by category
    links: pd.DataFrame  # sku, store, url
    rules: dict[str, Any]
    metadata: dict[str, Any]
    weekly_error: float  # WAPE of the forecast in the final weeks
    forecast_bias: float  # 0.09 means the forecast ran 9% too high in the final weeks


def final_score(metrics: Mapping[str, Any], name: str) -> float:
    """A forecast score over all products in the final weeks, for the model we use."""
    found = [
        row[name]
        for row in metrics["forecast"]
        if row["period"].startswith("final") and (row["view"], row["model"]) == ("all", "boosting")
    ]
    if len(found) != 1:
        raise NotReady(f"Expected one final forecast error, found {len(found)}")
    return found[0]


@cache
def load() -> Saved:
    """Read the saved outputs. Later calls return the same object."""
    for path in (INPUTS_FILE, ELASTICITY_FILE, METADATA_FILE, METRICS_FILE):
        if not path.is_file():
            raise NotReady(
                f"{path.name} is missing. Run `pricing.cli train`, then `pricing.cli optimize`."
            )
    inputs = pd.read_parquet(INPUTS_FILE)
    metadata = json.loads(METADATA_FILE.read_text(encoding="utf-8"))
    metrics = json.loads(METRICS_FILE.read_text(encoding="utf-8"))
    table = pd.read_parquet(ELASTICITY_FILE)
    table = table[table["version"] == metadata["main_elasticity"]]
    return Saved(
        items={item["sku"]: item for item in inputs.to_dict("records")},
        elasticities={row["category"]: row for row in table.to_dict("records")},
        links=pd.read_csv(LINKS_FILE, dtype=str),
        rules=load_config("optimize"),
        metadata=metadata,
        weekly_error=final_score(metrics, "wape"),
        forecast_bias=final_score(metrics, "bias"),
    )


def number(value: Any) -> float | None:
    """A plain number, or None when it is not known. NaN and infinity are not valid JSON."""
    return float(value) if value is not None and math.isfinite(value) else None


def get_item(sku: str) -> dict[str, Any]:
    try:
        return load().items[sku]
    except KeyError:
        raise UnknownProduct(
            f"No product has the SKU {sku!r}. SKUs have 5 digits, such as "
            f"{next(iter(load().items))!r}. GET /products lists them all."
        ) from None


def rules_with(limits: Mapping[str, float] | None = None, objective: str | None = None) -> dict:
    """The rules of `config/optimize.yaml` with the user's own limits put over them."""
    rules = load().rules
    limits = dict(limits or {})
    for name, share in limits.items():
        if name not in LIMIT_RANGES:
            raise InvalidLimit(f"Unknown limit {name!r}. Use one of: {', '.join(LIMIT_RANGES)}.")
        low, high = LIMIT_RANGES[name]
        if not low <= share <= high:  # also refuses NaN
            raise InvalidLimit(f"{name} must be between {low} and {high}, not {share}.")
    if objective is not None and objective not in OBJECTIVES:
        raise InvalidLimit(f"objective must be one of {', '.join(OBJECTIVES)}, not {objective!r}.")
    merged = {**rules["limits"], **limits}
    # Prices just outside the maximum change must be searched too, or that limit is never named.
    beyond = load_config("service")["search_beyond_change"]
    width = max(rules["search_width"], round(merged["maximum_change"] + beyond, 6))
    return {
        **rules,
        "limits": merged,
        "objective": objective or rules["objective"],
        "search_width": width,
    }


def status() -> dict[str, Any]:
    """What is loaded, and for which week."""
    saved = load()
    first = next(iter(saved.items.values()))
    return {
        "status": "ok",
        "products": len(saved.items),
        "sales_data_until": first["forecast_day"].date(),
        "forecast_week_from": first["week_start"].date(),
        "trained_until_week": saved.metadata["trained_on"]["last_week"],
        "note": SIMULATED,
    }


def products() -> list[dict[str, Any]]:
    """Every product with its current simulated price."""
    return [
        {
            "sku": sku,
            "name": item["name"],
            "category": item["category"],
            "price": number(item["price"]),
            "priced": not item["excluded_reason"],
        }
        for sku, item in load().items.items()
    ]


def forecast(sku: str) -> dict[str, Any]:
    """Expected units at the current price in the 7 days after the last day of the data."""
    item = get_item(sku)
    units = item["units_per_week"] * item["open_days"] / 7
    return {
        "sku": sku,
        "name": item["name"],
        "week_from": item["week_start"].date(),
        "week_to": (item["week_start"] + pd.Timedelta(days=6)).date(),
        "price": number(item["price"]),
        "expected_units": number(units),
        "open_days": int(item["open_days"]),
        "stock": number(item["stock"]) if item["stock_known"] else None,
        "typical_weekly_error": load().weekly_error,
    }


def elasticity(sku: str) -> dict[str, Any]:
    """The price effect used for this product: one estimate per category."""
    item = get_item(sku)
    found = load().elasticities.get(item["category"], {})
    if item["excluded_reason"]:
        meaning = f"Not estimated: {item['excluded_reason']}."
        found = {}
    elif not found:
        meaning = "Not estimated for this category."
    else:
        change = 0.95 ** found["estimate"] - 1
        meaning = f"A 5% lower price should raise demand by about {change:.0%}."
    return {
        "sku": sku,
        "name": item["name"],
        "category": item["category"],
        "elasticity": number(found.get("estimate")),
        "low": number(found.get("low")),
        "high": number(found.get("high")),
        "meaning": meaning,
    }


def optimize(
    sku: str, limits: Mapping[str, float] | None = None, objective: str | None = None
) -> dict[str, Any]:
    """Run the optimiser for one product, with the user's own limits if given."""
    item, rules = get_item(sku), rules_with(limits, objective)
    found = recommend(item, rules)
    counts = ("new_price", "price_change", "demand_change", "expected_gain",
              "expected_units_now", "expected_profit_now", "expected_profit_new")  # fmt: skip
    return {
        "sku": sku,
        "name": item["name"],
        "week_from": item["week_start"].date(),
        "action": found["action"],
        "current_price": number(item["price"]),
        "simulated_competitor_price": number(item["competitor_price"]),
        **{name: number(found[name]) for name in counts},
        "reason": found["reason"],
        "hold_reason": found["hold_reason"],
        "active_limits": [LIMIT_NAMES.get(name, name) for name in found["active_limits"]],
        "broken_now": [LIMIT_NAMES.get(name, name) for name in found["broken_now"]],
        "objective": rules["objective"],
        "limits": rules["limits"],
    }


def recommendations() -> dict[str, Any]:
    """The advice for every product at the shop's usual limits, and the gain for the whole shop."""
    rows = [{**optimize(sku), "category": item["category"]} for sku, item in load().items.items()]
    now = sum(row["expected_profit_now"] for row in rows)
    new = sum(row["expected_profit_new"] for row in rows)
    changed = sum(row["action"] == "CHANGE" for row in rows)
    return {
        "products": rows,
        "to_change": changed,
        "to_hold": len(rows) - changed,
        "expected_gain": relative_gain(new, now),
    }


def till_sample(file: str, first: int, last: int) -> tuple[list[list[str]], pd.DataFrame]:
    """Lines of a raw till export as they are, and the cleaned rows that came from them."""
    path = RAW_DIR / "pos" / file
    if not (path.is_file() and TILL_FILE.is_file()):
        raise NotReady(f"{file} or its cleaned version is missing. Run `pricing.cli clean`.")
    with path.open(encoding="utf-8", errors="replace", newline="") as lines:
        raw = [row for number, row in enumerate(csv.reader(lines), 1) if first <= number <= last]
    clean = pd.read_parquet(TILL_FILE)
    clean = clean[(clean["file"] == file) & clean["line"].between(first, last)]
    names = {sku: item["name"] for sku, item in load().items.items()}
    return raw, clean.assign(name=clean["sku"].map(names)).sort_values("line", ignore_index=True)


def curve(
    sku: str, limits: Mapping[str, float] | None = None, objective: str | None = None
) -> dict[str, Any]:
    """Expected profit and revenue at each price around today's, against today's price.

    Uses the engine's own formula and limit checks. `points` is empty when the effect of price
    is not known, as for RAM. `allowed_low`, `allowed_high` and `best`, the allowed price that earns
    most, are None when no price is allowed.
    """
    item, rules = get_item(sku), rules_with(limits, objective)
    needed = (item["price"], item["unit_cost"], item["elasticity"], item["units_per_week"])
    empty = {"points": pd.DataFrame(), "allowed_low": None, "allowed_high": None, "best": None}
    if item["excluded_reason"] or any(number(part) is None for part in needed):
        return empty
    width = rules["search_width"]
    if item["n_stores"] > 0:  # wide enough to show where the competitor stands
        width = max(width, abs(item["competitor_price"] / item["price"] - 1) + 0.02)
    prices = candidate_prices(item["price"], width, rules["rounding"])
    checks = limit_checks(prices, item, rules["limits"])
    allowed = prices[np.logical_and.reduce(list(checks.values()))]
    best = (
        float(allowed[value(allowed, item, rules["objective"]).argmax()]) if len(allowed) else None
    )

    prices = np.union1d(prices, [item["price"]])
    units = item["units_per_week"] * item["open_days"] / 7
    points = pd.DataFrame({"price": prices})
    points["units"] = units * (prices / item["price"]) ** item["elasticity"]
    for name in OBJECTIVES:
        now = float(value([item["price"]], item, name)[0])
        earned = value(prices, item, name)
        points[name] = units * earned
        points[f"{name}_change"] = [relative_gain(new, now) for new in earned]
    return {
        "points": points,
        "allowed_low": float(allowed.min()) if len(allowed) else None,
        "allowed_high": float(allowed.max()) if len(allowed) else None,
        "best": best,
    }


@cache
def clean_history() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Clean daily table, and the median simulated competitor price known on each day."""
    for path in (DAILY_FILE, COMPETITORS_FILE):
        if not path.is_file():
            raise NotReady(f"{path.name} is missing. Run `pricing.cli clean`.")
    columns = ["date", "sku", "status", "units", "price"]
    daily = pd.read_parquet(DAILY_FILE, columns=columns)
    days = pd.DatetimeIndex(sorted(daily["date"].unique()))
    max_age = load_config("features")["competitor_max_age_days"]
    _, median, _ = known_competitors(pd.read_parquet(COMPETITORS_FILE), days, max_age)
    return daily, median


def history(sku: str, weeks: int = 52) -> pd.DataFrame:
    """Units sold per week, with the price and competitor price on the last day of the week.

    `full_week` is False if the product was out of stock, the shop closed or an export missing on
    any day: low sales in such a week do not mean low demand.
    """
    get_item(sku)
    daily, median = clean_history()
    rows = daily[daily["sku"] == sku].set_index("date").sort_index()
    starts = week_starts(rows.index)
    rows = rows.assign(competitor_price=median[sku]).loc[starts[0] :]
    rows["week_start"] = starts.repeat(WEEK)
    table = rows.groupby("week_start").agg(
        units=("units", "sum"),
        full_week=("status", lambda status: status.eq("open").all()),
        price=("price", "last"),
        competitor_price=("competitor_price", "last"),
    )
    return table.astype({"units": float}).tail(weeks).reset_index()


def latest_scraped(store: str) -> tuple[str, pd.DataFrame] | None:
    """Day and listings of the last finished scrape of a store."""
    files: list[Path] = sorted(SCRAPED_DIR.glob(f"*/{store}.csv"))
    # The folder name is the day. A file exists only when the whole store was read.
    return (files[-1].parts[-2], pd.read_csv(files[-1])) if files else None


def competitors(sku: str) -> dict[str, Any]:
    """Latest real store prices, kept apart from the simulated price and its older date."""
    item, links = get_item(sku), load().links
    stock_words = {"yes": True, "no": False}  # anything else means unknown
    prices = []
    for link in links[links["sku"] == sku].itertuples():
        latest = latest_scraped(link.store)
        if latest is None:
            continue
        day, listings = latest
        rows = listings[listings["url"] == link.url]
        row = rows.iloc[0] if len(rows) else None
        prices.append(
            {
                "store": link.store,
                "scraped_on": day,
                "listed": row is not None,
                "price": None if row is None else number(row["price"]),
                "in_stock": None if row is None else stock_words.get(row["in_stock"]),
                "url": link.url,
            }
        )
    return {
        "sku": sku,
        "name": item["name"],
        "simulated_price": number(item["price"]),
        "simulated_price_date": item["forecast_day"].date(),
        "scraped_prices": prices,
        "note": "The two dates differ, so scraped prices are for information only. "
        "The recommendation uses simulated competitor prices instead.",
    }
