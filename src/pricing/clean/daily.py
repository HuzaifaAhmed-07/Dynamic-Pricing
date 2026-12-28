"""The table all later phases start from: one row per product and day."""

import numpy as np
import pandas as pd


def missing_export_days(pos: pd.DataFrame, days: pd.DatetimeIndex, closed: pd.DatetimeIndex):
    """Open days without a single till line. A shop with 11 counter sales a day has no such day."""
    return days.difference(closed).difference(pd.DatetimeIndex(pos["when"].dt.normalize()))


def listed_prices(pos: pd.DataFrame, online: pd.DataFrame) -> pd.Series:
    """The rate written on most lines of a day, both channels. Returns carry an old rate."""
    columns = ["date", "sku", "rate"]
    lines = pd.concat([pos.loc[pos["kind"] == "sale", columns], online[columns]])
    counts = lines.dropna().groupby(columns).size().rename("lines").reset_index()
    counts = counts.sort_values(["lines", "rate"], kind="stable")
    return counts.groupby(["date", "sku"])["rate"].last()


def build_sku_day(
    pos: pd.DataFrame, online: pd.DataFrame, stock: pd.DataFrame, purchases: pd.DataFrame,
    items: pd.DataFrame, days: pd.DatetimeIndex, closed: pd.DatetimeIndex,
    missing: pd.DatetimeIndex,
) -> pd.DataFrame:  # fmt: skip
    """Units, price, cost and status of every product on every day.

    Units are what customers asked for and the shop could sell: returns, refused and cancelled
    orders are counted in their own columns. Unknown counter sales are empty, never zero.
    """
    index = pd.MultiIndex.from_product([days, items["sku"]], names=["date", "sku"])
    table = pd.DataFrame(index=index)

    def total(lines: pd.DataFrame, column: str = "quantity") -> pd.Series:
        return lines.groupby(["date", "sku"])[column].sum().reindex(index, fill_value=0)

    sale = pos["kind"] == "sale"
    wanted = online["is_demand"]
    table["units_counter"] = total(pos[sale])
    table["units_online"] = total(online[wanted])
    table["units_returned_counter"] = -total(pos[pos["kind"] == "return"])
    table["units_cancelled_online"] = total(online[wanted & online["outcome"].eq("cancelled")])
    back = online["outcome"].isin(["refused", "returned"])
    table["units_refused_or_returned_online"] = total(online[wanted & back])
    table["revenue_counter"] = total(pos, "amount")
    table["revenue_online"] = total(online[online["outcome"].eq("delivered")], "total")

    table["price"] = listed_prices(pos, online).reindex(index)
    table["price_seen"] = table["price"].notna()
    table["price"] = table.groupby("sku")["price"].ffill()
    dates = index.get_level_values("date").to_series(index=index)
    last_seen = dates.where(table["price_seen"]).groupby("sku").ffill()
    table["days_since_price_seen"] = (dates - last_seen).dt.days
    cost = purchases.groupby(["received", "sku"])["unit_cost"].last().rename_axis(["date", "sku"])
    table["unit_cost"] = cost.reindex(index).groupby("sku").ffill()

    counts = stock.set_index(["date", "sku"])
    table["closing_stock"] = counts["closing"].reindex(index)
    table["stock_count_ok"] = counts["count_ok"].reindex(index).eq(True)
    table["delivered_units"] = total(purchases.rename(columns={"received": "date"}))
    table = table.reset_index().merge(items[["sku", "category"]], on="sku")

    # Compare with the previous count, which skips closed days.
    is_closed, is_missing = table["date"].isin(closed), table["date"].isin(missing)
    empty = table["closing_stock"].eq(0) & table["stock_count_ok"]
    was_empty = empty[~is_closed].groupby(table["sku"]).shift(1).reindex(table.index).eq(True)
    # A return can put one unit back for a moment, so a day with a sale had stock.
    sold = table["units_counter"] + table["units_online"] > 0
    table["no_stock_all_day"] = empty & was_empty & ~sold & table["delivered_units"].eq(0)
    table["ran_out_during_day"] = empty & ~table["no_stock_all_day"]
    table["pos_export_missing"] = is_missing
    table["status"] = np.select(
        [is_closed, is_missing, empty], ["closed", "missing_export", "stockout"], "open"
    )

    table["units_counter"] = table["units_counter"].astype("Float64").mask(is_closed | is_missing)
    table["units_online"] = (
        table["units_online"].astype("Float64").mask(is_closed & table["units_online"].eq(0))
    )
    for name in ("units_returned_counter", "revenue_counter"):
        table[name] = table[name].astype("Float64").mask(is_missing)
    table["units"] = table["units_counter"] + table["units_online"]
    table["revenue"] = table["revenue_counter"] + table["revenue_online"]
    first = ["date", "sku", "category", "status", "units"]
    return table[first + [c for c in table.columns if c not in first]]
