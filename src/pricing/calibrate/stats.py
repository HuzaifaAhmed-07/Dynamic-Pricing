"""Measure demand patterns, as described in docs/DATA_SPEC.md section 0."""

from typing import Any

import numpy as np
import pandas as pd

DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def daily_lines(orders: pd.DataFrame, first: pd.Timestamp, last: pd.Timestamp) -> pd.Series:
    """Order lines per day, with zero on days without orders."""
    return orders.groupby("date").size().reindex(pd.date_range(first, last), fill_value=0)


def find_sale_spikes(daily: pd.Series, window: int, times_median: float) -> pd.Series:
    """True on days with far more orders than the days around them."""
    # At least 1, so that a quiet period does not turn ordinary days into spikes.
    usual = daily.rolling(window, center=True, min_periods=1).median().clip(lower=1)
    return daily > times_median * usual


def near_eid(days: pd.DatetimeIndex, eids: list, before: int, after: int) -> np.ndarray:
    """True on days in the window around any Eid."""
    near = np.zeros(len(days), dtype=bool)
    for eid in pd.to_datetime(eids):
        near |= (days >= eid - pd.Timedelta(days=before)) & (days <= eid + pd.Timedelta(days=after))
    return near


def weekday_pattern(daily: pd.Series, use: np.ndarray, window: int) -> dict[str, float]:
    """Average of each weekday relative to the usual level around it. The mean is 1."""
    normal = daily.where(use)
    level = normal.rolling(window, center=True, min_periods=7).mean()
    ratio = normal / level
    factors = ratio.groupby(daily.index.day_of_week).mean()
    return dict(zip(DAY_NAMES, (factors / factors.mean()).round(3).tolist(), strict=True))


def monthly_pattern(daily: pd.Series, use: np.ndarray) -> tuple[dict[int, float], float]:
    """Month factors (mean 1) after removing growth, and that growth per year.

    Fits log(average daily lines) = trend + month effect, one row per month in the data.
    """
    chosen = daily[use]
    months = chosen.groupby(chosen.index.to_period("M")).agg(["mean", "size"])
    months = months[months["mean"] > 0]
    time = (months.index.year * 12 + months.index.month).to_numpy()
    month_number = months.index.month.to_numpy()
    design = np.column_stack(
        [(time - time.mean()) / 12, *[(month_number == m).astype(float) for m in range(1, 13)]]
    )
    weight = np.sqrt(months["size"].to_numpy())  # months with more usable days count more
    solution, *_ = np.linalg.lstsq(
        design * weight[:, None], np.log(months["mean"].to_numpy()) * weight, rcond=None
    )
    factors = np.exp(solution[1:])
    factors = (factors / factors.mean()).round(3).tolist()
    return dict(zip(range(1, 13), factors, strict=True)), round(float(np.expm1(solution[0])), 3)


def by_day_type(orders: pd.DataFrame, measure) -> dict[str, float]:
    """Apply `measure` to normal days and sale days separately."""
    return {
        "normal_days": round(float(measure(orders[~orders["is_sale_day"]])), 4),
        "sale_days": round(float(measure(orders[orders["is_sale_day"]])), 4),
    }


def sku_day_statistics(
    orders: pd.DataFrame, spikes: pd.Series, min_active_days: int
) -> pd.DataFrame:
    """Per SKU between its first and last sale, without sale spikes.

    Columns: average daily units, share of days with no sales, and variability (sd / mean).
    """
    normal_days = spikes.index[~spikes]
    units = orders[~orders["is_sale_day"]].groupby(["sku", "date"])["quantity"].sum()
    rows = []
    for sku, sales in units.groupby(level="sku"):
        dates = sales.index.get_level_values("date")
        if (dates.max() - dates.min()).days + 1 < min_active_days:
            continue
        days = int(((normal_days >= dates.min()) & (normal_days <= dates.max())).sum())
        values = sales.to_numpy(dtype=float)
        mean = values.sum() / days
        variance = max((values**2).sum() / days - mean**2, 0.0)
        rows.append((sku, mean, 1 - len(values) / days, variance**0.5 / mean))
    return pd.DataFrame(rows, columns=["sku", "daily_units", "zero_share", "variability"])


def summarise_bands(skus: pd.DataFrame, edges: list[float]) -> dict[str, dict[str, float]]:
    """Median statistics for SKUs that sell at a similar rate."""
    bins = [0, *edges, np.inf]
    names = [f"under {edges[0]}", *[f"{a}-{b}" for a, b in zip(edges, edges[1:], strict=False)]]
    names.append(f"{edges[-1]} and over")
    band = pd.cut(skus["daily_units"], bins, labels=names, right=False)
    result = {}
    for name in names:
        group = skus[band == name]
        if group.empty:
            result[name] = {"skus": 0}
            continue
        result[name] = {
            "skus": len(group),
            "median_zero_share": round(float(group["zero_share"].median()), 3),
            "median_variability": round(float(group["variability"].median()), 3),
        }
    return result


def top_share(orders: pd.DataFrame, fraction: float = 0.2) -> float:
    """Share of units sold by the best-selling `fraction` of SKUs."""
    units = orders.groupby("sku")["quantity"].sum().sort_values(ascending=False)
    return round(float(units.head(round(len(units) * fraction)).sum() / units.sum()), 3)


def measure_all(
    orders: pd.DataFrame,
    first: pd.Timestamp,
    last: pd.Timestamp,
    settings: dict[str, Any],
    eids: list,
    sale_days: pd.Series | None = None,
) -> dict[str, dict[str, Any]]:
    """Return every calibration entry: group, value, number of order lines and method.

    `sale_days` marks sale days per date when they are known; otherwise they are detected.
    """
    spike_rule, eid_rule = settings["sale_spike"], settings["eid_window"]
    daily = daily_lines(orders, first, last)
    if sale_days is None:
        spikes = find_sale_spikes(daily, spike_rule["window_days"], spike_rule["times_median"])
    else:
        spikes = sale_days.reindex(daily.index)
    orders = orders.assign(is_sale_day=orders["date"].map(spikes))
    normal = ~spikes.to_numpy()
    eid = near_eid(daily.index, eids, eid_rule["days_before"], eid_rule["days_after"])

    month_factors, growth = monthly_pattern(daily, normal & ~eid)
    month_factors_with_eid, _ = monthly_pattern(daily, normal)
    normal_orders = orders[~orders["is_sale_day"]]
    known = orders[orders["outcome"].notna()]
    cod = known[known["payment_type"] == "cash_on_delivery"]
    paid = orders[orders["payment_type"] != "internal"]
    discounted = orders[orders["discount"] > 0]
    depth = discounted["discount"] / (discounted["price"] * discounted["quantity"])
    discounted = discounted.assign(depth=depth)[depth.between(0, 1, inclusive="neither")]
    per_order = orders.groupby("order_id")["quantity"].sum()
    skus = sku_day_statistics(orders, spikes, settings["realism"]["min_active_days"])
    usual_day = float(daily[normal].mean())
    normal_units = (
        normal_orders.groupby("date")["quantity"].sum().reindex(daily.index[normal], fill_value=0)
    )
    rule = f"sale day = over {spike_rule['times_median']} times the {spike_rule['window_days']}-day"
    rule += " centred median of order lines"

    normal_sku_lines = normal_orders["sku"].isin(skus["sku"]).sum()

    entries: dict[str, dict[str, Any]] = {}

    def add(name: str, group: str, value: Any, rows: int, method: str) -> None:
        entries[name] = {"group": group, "value": value, "rows": int(rows), "method": method}

    def add_by_day_type(name: str, lines: pd.DataFrame, measure, method: str) -> None:
        add(name, "fitted", by_day_type(lines, measure), len(lines), method)
        on_sale = int(lines["is_sale_day"].sum())
        entries[name]["rows_by_day_type"] = {
            "normal_days": len(lines) - on_sale,
            "sale_days": on_sale,
        }

    def outcome_share(outcome: str):
        return lambda part: (part["outcome"] == outcome).mean()

    add(
        "weekday_factors",
        "fitted",
        weekday_pattern(daily, normal, settings["weekday_window_days"]),
        len(normal_orders),
        "lines per day divided by the local average, averaged by weekday; sale days left out",
    )
    add(
        "month_factors",
        "fitted",
        month_factors,
        daily[normal & ~eid].sum(),
        "log-linear growth trend and month effects fitted together; sale days and days near Eid "
        "left out; each month is seen only two or three times",
    )
    add(
        "month_factors_eid_included",
        "information",
        month_factors_with_eid,
        len(normal_orders),
        "same as month_factors but keeping the days near Eid, for comparison only",
    )
    add(
        "growth_per_year",
        "information",
        growth,
        daily[normal & ~eid].sum(),
        "the trend removed from month_factors; it describes that marketplace, not our shop",
    )
    add(
        "sale_spikes",
        "fitted",
        {
            "days_per_year": round(float(spikes.sum() / len(daily) * 365.25), 1),
            "median_times_normal_day": round(float(daily[spikes].median() / usual_day), 2),
            "share_of_lines": round(float(orders["is_sale_day"].mean()), 3),
            "share_of_spike_days_in_november": round(
                float((daily.index[spikes].month == 11).mean()), 3
            ),
        },
        orders["is_sale_day"].sum(),
        rule,
    )
    add_by_day_type(
        "cancelled_rate",
        known,
        outcome_share("cancelled"),
        "cancelled lines / lines with a final status; online orders only",
    )
    add_by_day_type(
        "refunded_or_returned_rate",
        known,
        outcome_share("refunded_or_returned"),
        "refunded or returned lines / lines with a final status; online orders only",
    )
    add_by_day_type(
        "cancelled_rate_cod",
        cod,
        outcome_share("cancelled"),
        "as cancelled_rate, cash on delivery only",
    )
    add_by_day_type(
        "refunded_or_returned_rate_cod",
        cod,
        outcome_share("refunded_or_returned"),
        "as refunded_or_returned_rate, cash on delivery only",
    )
    add_by_day_type(
        "discounted_share",
        orders,
        lambda part: (part["discount"] > 0).mean(),
        "share of lines with a discount",
    )
    add_by_day_type(
        "discount_depth",
        discounted,
        lambda part: part["depth"].median(),
        "median discount / (price x quantity) among discounted lines",
    )
    add(
        "payment_mix",
        "fitted",
        paid["payment_type"].value_counts(normalize=True).round(3).to_dict(),
        len(paid),
        "share of lines; internal credit entries left out",
    )
    add(
        "units_per_order",
        "held_out",
        {
            "mean": round(float(per_order.mean()), 3),
            "share_with_one_unit": round(float((per_order == 1).mean()), 3),
        },
        len(orders),
        "units of this category in each order",
    )
    add(
        "top_20_percent_share",
        "held_out",
        top_share(orders),
        len(orders),
        "share of units from the best-selling 20% of SKUs",
    )
    add(
        "sku_day_bands",
        "held_out",
        summarise_bands(skus, settings["realism"]["daily_units_band_edges"]),
        normal_sku_lines,
        "SKUs grouped by average daily units between first and last sale; sale days left out; "
        "variability = sd / mean of daily units",
    )
    add(
        "category_day",
        "held_out",
        {
            "mean_units": round(float(normal_units.mean()), 2),
            "variability": round(float(normal_units.std(ddof=0) / normal_units.mean()), 3),
            "zero_share": round(float((normal_units == 0).mean()), 3),
        },
        len(normal_orders),
        "units per day for the whole category; sale days left out; fallback for sku_day_bands",
    )
    return entries
