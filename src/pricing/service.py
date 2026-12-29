"""Saved outputs and the optimiser, for the API and the dashboard.

Both use only this module, so they can never give different answers. Nothing is trained here.
"""

import json
import math
from collections.abc import Mapping
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

import pandas as pd

from pricing.config import load_config
from pricing.optimize.engine import recommend
from pricing.optimize.run import INPUTS_FILE
from pricing.paths import CONFIG_DIR, MODELS_DIR, RAW_DIR

ELASTICITY_FILE = MODELS_DIR / "elasticity_category.parquet"
METADATA_FILE = MODELS_DIR / "metadata.json"
METRICS_FILE = MODELS_DIR / "metrics.json"
LINKS_FILE = CONFIG_DIR / "product_links.csv"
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


def final_error(metrics: Mapping[str, Any]) -> float:
    """Weekly error over all products in the final weeks, for the model we use."""
    found = [
        row["wape"]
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
    table = pd.read_parquet(ELASTICITY_FILE)
    table = table[table["version"] == metadata["main_elasticity"]]
    return Saved(
        items={item["sku"]: item for item in inputs.to_dict("records")},
        elasticities={row["category"]: row for row in table.to_dict("records")},
        links=pd.read_csv(LINKS_FILE, dtype=str),
        rules=load_config("optimize"),
        metadata=metadata,
        weekly_error=final_error(json.loads(METRICS_FILE.read_text(encoding="utf-8"))),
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
    for name, value in limits.items():
        if name not in LIMIT_RANGES:
            raise InvalidLimit(f"Unknown limit {name!r}. Use one of: {', '.join(LIMIT_RANGES)}.")
        low, high = LIMIT_RANGES[name]
        if not low <= value <= high:  # also refuses NaN
            raise InvalidLimit(f"{name} must be between {low} and {high}, not {value}.")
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
