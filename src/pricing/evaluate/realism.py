"""Compare simulated online orders with the real reference orders.

Both sides are measured with the same code, except sale days: they are detected in the real orders
and taken from the calendar for the simulated ones. The held-out group is the honest evidence, apart
from units per order (see UNITS_NOTE).
"""

from typing import Any

import pandas as pd

from pricing.calibrate.stats import measure_all
from pricing.config import load_config

TOLERANCE = 0.20  # a larger relative gap is called a mismatch
KEPT = "Kaggle value used"
NOTES = {
    "weekday_factors": KEPT,
    "month_factors": "by choice: the interview sets Aug and Sep to 1.5 and overrides Kaggle; other "
    "months use Kaggle at half strength",
    "sale_spikes": "by choice: 12 sale days a year at 3 times normal, so that they do not hide the "
    "effect of price",
    "cancelled_rate_cod": KEPT + " (cash on delivery orders)",
    "refunded_or_returned_rate_cod": "by choice: 5% is assumed, between the interview and Kaggle; "
    "the real rate on cash on delivery is much higher",
    "discounted_share": KEPT,
    "discount_depth": KEPT,
}
UNITS_NOTE = (
    "weak evidence: the real value had been seen before the simulator's chance of a second unit "
    "was chosen"
)
STEADY_NOTE = (
    "real products sell in bursts (own promotions, listings that come and go) that the simulator "
    "does not have, so our sales are easier to forecast than real ones"
)


def as_reference_orders(ledger: pd.DataFrame) -> pd.DataFrame:
    """Simulated online orders in the format of the reference orders. All statuses are kept."""
    online = ledger[ledger["channel"] == "online"]
    outcome = online["outcome"].replace(
        {"refused": "refunded_or_returned", "returned": "refunded_or_returned"}
    )
    return pd.DataFrame(
        {
            "date": online["date"],
            "sku": online["sku"],
            "order_id": online["bill"],
            "quantity": online["quantity"].astype(float),
            "price": online["rate"].astype(float),
            "discount": online["discount"].astype(float),
            "outcome": outcome,
            "payment_type": "cash_on_delivery",
        }
    ).reset_index(drop=True)


def band_note(part: str, used: bool) -> str:
    if not used:
        return "band has too few SKUs on one side"
    return STEADY_NOTE


def band_value(band: dict[str, float], part: str) -> float | None:
    """Zero-sales days are compared as days WITH a sale: near 100%, any two shares look alike."""
    if part == "median_selling_day_share" and "median_zero_share" in band:
        return round(1 - band["median_zero_share"], 3)
    return band.get(part)


def choose_level(real: dict, simulated: dict, rule: dict[str, Any]) -> tuple[str, list[str]]:
    """Compare per SKU inside bands, or per category and day when too few SKUs are covered."""
    usable = [
        band
        for band in real
        if real[band]["skus"] >= rule["min_real_skus_per_band"]
        and simulated[band]["skus"] >= rule["min_simulated_skus_per_band"]
    ]
    total = sum(band["skus"] for band in simulated.values())
    covered = sum(simulated[band]["skus"] for band in usable) / max(total, 1)
    enough = covered >= rule["min_share_of_simulated_skus_covered"]
    return ("sku_day" if enough else "category_day"), usable


def compare(ledger: pd.DataFrame, days: pd.DatetimeIndex, sale_day) -> pd.DataFrame:
    """One row per statistic: real, simulated, their ratio and what it means."""
    settings, real = load_config("calibrate"), load_config("calibration")
    events = load_config("calendar")["events"]
    orders = as_reference_orders(ledger)
    simulated = measure_all(
        orders, days[0], days[-1], settings,
        events["eid_ul_fitr"] + events["eid_ul_adha"], pd.Series(sale_day, index=days),
    )  # fmt: skip
    rows: list[dict[str, Any]] = []

    def add(name, part, a, b, level="", n_real=None, n_sim=None, note="", used=True) -> None:
        ratio = b / a if a else None
        verdict = "close" if ratio and abs(ratio - 1) <= TOLERANCE else "mismatch"
        rows.append(
            {
                "group": real[name]["group"],
                "statistic": name,
                "part": part,
                "level": level,
                "real": a,
                "simulated": b,
                "ratio": round(ratio, 3) if ratio else None,
                "n_real": real[name]["rows"] if n_real is None else n_real,
                "n_simulated": simulated[name]["rows"] if n_sim is None else n_sim,
                "verdict": verdict if used else "not compared",
                "note": note,
            }
        )

    for name, note in NOTES.items():
        for part, value in real[name]["value"].items():
            add(name, part, value, simulated[name]["value"][part], note=note)
    add(
        "payment_mix", "cash_on_delivery", real["payment_mix"]["value"]["cash_on_delivery"], 1.0,
        note="left out: our online shop takes cash on delivery only", used=False,
    )  # fmt: skip

    for part, value in real["units_per_order"]["value"].items():
        add(
            "units_per_order",
            part,
            value,
            simulated["units_per_order"]["value"][part],
            note=UNITS_NOTE,
        )
    add(
        "top_20_percent_share", "share", real["top_20_percent_share"]["value"],
        simulated["top_20_percent_share"]["value"],
        note="a shop with 60 chosen products has no long tail of rarely sold ones; the marketplace "
        "had 2,236 SKUs",
    )  # fmt: skip

    bands, own = real["sku_day_bands"]["value"], simulated["sku_day_bands"]["value"]
    level, usable = choose_level(bands, own, settings["realism"])
    for band in bands:
        for part in ("median_selling_day_share", "median_variability"):
            use = level == "sku_day" and band in usable
            add(
                "sku_day_bands", f"{band} units a day: {part}", band_value(bands[band], part),
                band_value(own[band], part), "sku_day", bands[band]["skus"], own[band]["skus"],
                band_note(part, use), use,
            )  # fmt: skip
    for part, value in real["category_day"]["value"].items():
        use = level == "category_day" and part != "mean_units"
        add(
            "category_day", part, value, simulated["category_day"]["value"][part], "category_day",
            note="" if use else "context only", used=use,
        )  # fmt: skip
    return pd.DataFrame(rows)
