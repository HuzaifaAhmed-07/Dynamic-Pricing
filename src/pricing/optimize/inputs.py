"""Everything the engine needs to know about a product on the forecast day."""

import numpy as np
import pandas as pd

from pricing.features.features import WEEK, build_features
from pricing.models.elasticity import count_price_changes
from pricing.models.forecast import predict_rate


def next_week_features(
    daily: pd.DataFrame, competitors: pd.DataFrame, items: pd.DataFrame, calendar: dict,
    config: dict,
) -> pd.DataFrame:  # fmt: skip
    """Features of the week after the last day of the data."""
    last = daily["date"].max()
    days = pd.date_range(last + pd.Timedelta(days=1), periods=WEEK)
    ahead = pd.MultiIndex.from_product([days, daily["sku"].unique()], names=["date", "sku"])
    ahead = ahead.to_frame(index=False)
    known = daily[daily["date"] == last].set_index("sku")
    for name in ("price", "unit_cost"):
        ahead[name] = ahead["sku"].map(known[name])
    flags = ("price_seen", "stock_count_ok", "no_stock_all_day", "ran_out_during_day",
             "pos_export_missing")  # fmt: skip
    ahead = ahead.assign(status="future", **dict.fromkeys(flags, False))
    longer = pd.concat([daily, ahead], ignore_index=True)
    config = {**config, "test_weeks": config["test_weeks"] + 1}
    table = build_features(longer, competitors, items, calendar, config)
    return table[table["week_start"] == days[0]].reset_index(drop=True)


def delivered_shares(daily: pd.DataFrame) -> pd.Series:
    """Share of ordered units that were kept and paid, per category: both channels, by their mix."""
    lost = {
        "units_counter": daily["units_returned_counter"],
        "units_online": daily["units_cancelled_online"] + daily["units_refused_or_returned_online"],
    }
    units = daily.groupby("category")[list(lost)].sum().astype(float)
    kept = {name: 1 - float(lost[name].sum()) / float(daily[name].sum()) for name in lost}
    return (units * pd.Series(kept)).sum(axis=1) / units.sum(axis=1)


def usual_markups(table: pd.DataFrame) -> pd.Series:
    """Median price / cost per category in the training weeks."""
    train = table[~table["is_test"]]
    return (train["price"] / train["unit_cost"]).groupby(train["category"]).median()


def decision_inputs(
    rows: pd.DataFrame, daily: pd.DataFrame, boosting, elasticity: pd.DataFrame,
    settings: dict, train_end: pd.Timestamp,
) -> pd.DataFrame:  # fmt: skip
    """One line per product and week, using only what is known on the forecast day.

    `elasticity` has one line per category: estimate and high (upper end of the 95% interval).
    """
    out = rows[["sku", "category", "week_start", "forecast_day", "price", "unit_cost"]].copy()
    out["n_stores"] = rows["n_stores"]
    out["competitor_price"] = rows["price"] / rows["price_vs_median"]
    out["open_days"] = rows["planned_open_days"]
    out["units_per_week"] = predict_rate("boosting", boosting, rows, settings["categories"])

    stock = daily[["date", "sku", "closing_stock", "stock_count_ok"]]
    out = out.merge(
        stock.rename(columns={"date": "forecast_day", "closing_stock": "stock"}),
        on=["forecast_day", "sku"], how="left", validate="m:1",
    )  # fmt: skip
    out["stock"] = out["stock"].astype(float)
    out["stock_known"] = out["stock_count_ok"].eq(True) & out["stock"].notna()
    out = out.drop(columns="stock_count_ok")

    seen = daily[daily["price_seen"]]
    for day in out["forecast_day"].unique():
        prices = seen[seen["date"] <= day].groupby("sku")["price"]
        here = out["forecast_day"] == day
        out.loc[here, "lowest_seen"] = out.loc[here, "sku"].map(prices.min()).astype(float)
        out.loc[here, "highest_seen"] = out.loc[here, "sku"].map(prices.max()).astype(float)

    past = daily[daily["date"] <= train_end]
    out["delivered_share"] = out["category"].map(delivered_shares(past))
    out["price_changes"] = out["sku"].map(count_price_changes(daily, train_end)).fillna(0)
    by_category = elasticity.set_index("category")
    out["elasticity"] = out["category"].map(by_category["estimate"])
    out["elasticity_high"] = out["category"].map(by_category["high"]).fillna(np.inf)
    out["excluded_reason"] = out["category"].map(settings["excluded_categories"]).fillna("")
    return out
