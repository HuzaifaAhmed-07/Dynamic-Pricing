"""Weekly table for the models: what is known on the forecast day, and what happened next.

Each row is one product and one week. The forecast day is the last day before the week. A listed
price is only seen when something sells, so any price from inside the week would reveal a sale.
"""

import numpy as np
import pandas as pd

from pricing.config import load_config
from pricing.paths import CLEAN_DIR, REPORTS_DIR

WEEK = 7
KEYS = ["sku", "week_start", "forecast_day", "is_test"]
# Results of the week itself: to learn from and to score, never to forecast with.
OUTCOMES = {
    "units": "units on available days (the target)",
    "available_days": "days on which sales show demand (adjust the target for it)",
    "usable": "enough available days to be a target",
    "price_seen_in_week": "something was ordered, so the listed price is known",
    "price_elasticity": "ELASTICITY ONLY: listed price, or log midpoint of last and next seen",
    "price_carry_forward": "ELASTICITY ONLY, for comparison: listed price, or the last seen price",
}
FEATURES = {
    "units_lag_1w": "units per available day x 7, last week",
    "units_lag_2w": "the same, 2 weeks ago",
    "units_lag_4w": "the same, 4 weeks ago",
    "units_mean_4w": "units per available day x 7, last 4 weeks",
    "units_mean_13w": "the same, last 13 weeks",
    "month": "month of the middle day of the week",
    "is_aug_sep": "middle day in August or September",
    "is_sale_week": "holds an online sale day",
    "sale_days": "number of online sale days",
    "salary_days": "days in the first week of a month",
    "ramadan_days": "days in Ramadan",
    "is_wedding_season": "middle day from November to February",
    "planned_open_days": "days not closed according to the calendar",
    "days_to_eid": "from the first day of the week to the next Eid, at most 60",
    "days_since_eid": "from the last Eid to the first day of the week, at most 60",
    "price": "last price known on the forecast day",
    "price_vs_normal": "price / own median price of the last 90 days",
    "price_vs_cheapest": "price / cheapest competitor price known on the forecast day",
    "price_vs_median": "price / median competitor price known on the forecast day",
    "n_stores": "competitors with a price of the last 7 days",
    "days_since_price_change": "days since the last price change we saw",
    "category": "product category",
    "unit_cost": "cost of the last delivery before the week",
    "age_days": "days since the product was added to the item list",
}


def week_starts(days: pd.DatetimeIndex) -> pd.DatetimeIndex:
    """First day of every full week, counted back from the last day."""
    count = len(days) // WEEK
    return days[len(days) - count * WEEK :: WEEK]


def is_available(daily: pd.DataFrame) -> pd.Series:
    """Days on which sales show demand. Running out during the day still counts."""
    selling = daily["status"].eq("open") | daily["ran_out_during_day"]
    return selling & daily["stock_count_ok"] & ~daily["pos_export_missing"] & daily["units"].notna()


def weekly_sales(daily: pd.DataFrame, starts: pd.DatetimeIndex) -> pd.DataFrame:
    """Units and available days per product (columns) and week (rows), side by side."""
    good = is_available(daily)
    number = (daily["date"] - starts[0]).dt.days // WEEK
    table = daily.assign(
        week_start=starts[0] + number * pd.Timedelta(days=WEEK),
        units=daily["units"].astype(float).where(good, 0),
        available_days=good.astype(int),
    )
    table = table[table["date"] >= starts[0]]
    return table.pivot_table(
        index="week_start", columns="sku", values=["units", "available_days"], aggfunc="sum"
    )


def sales_history(sales: pd.DataFrame, config: dict) -> pd.DataFrame:
    """Past full weeks only. Days that were not available are left out, not counted as zero."""
    units, days = sales["units"], sales["available_days"]
    parts = {}
    weekly = (units / days * WEEK).where(days >= config["minimum_available_days"])
    for lag in config["lag_weeks"]:
        parts[f"units_lag_{lag}w"] = weekly.shift(lag)
    for weeks in config["average_weeks"]:
        total = units.shift(1).rolling(weeks, min_periods=1).sum()
        seen = days.shift(1).rolling(weeks, min_periods=1).sum()
        parts[f"units_mean_{weeks}w"] = (total / seen.where(seen > 0) * WEEK).where(
            seen >= config["minimum_available_days"]
        )
    return pd.concat({k: v.stack(future_stack=True) for k, v in parts.items()}, axis=1)


def calendar_features(starts: pd.DatetimeIndex, calendar: dict, config: dict) -> pd.DataFrame:
    """Known long in advance, so these describe the week itself."""

    def dates(values: list) -> pd.DatetimeIndex:
        return pd.DatetimeIndex(pd.to_datetime(values)).sort_values()

    events = calendar["events"]
    eids = dates(events["eid_ul_fitr"] + events["eid_ul_adha"])
    ramadan = [
        day
        for first, last in zip(events["ramadan_start"], events["eid_ul_fitr"], strict=True)
        for day in pd.date_range(first, last, inclusive="left")
    ]
    sale, closed = dates(calendar["online_sale_days"]), dates(calendar["closed_days"])
    limit = config["eid_window_days"]
    rows = []
    for start in starts:
        days = pd.date_range(start, periods=WEEK)
        month = days[WEEK // 2].month
        gaps = (eids - start).days
        rows.append(
            {
                "month": month,
                "is_aug_sep": month in config["peak_months"],
                "is_sale_week": bool(days.isin(sale).any()),
                "sale_days": days.isin(sale).sum(),
                "salary_days": (days.day <= config["salary_days"]).sum(),
                "ramadan_days": days.isin(ramadan).sum(),
                "is_wedding_season": month in config["wedding_months"],
                "planned_open_days": WEEK - days.isin(closed).sum(),
                "days_to_eid": min([limit, *gaps[gaps >= 0]]),
                "days_since_eid": min([limit, *-gaps[gaps < 0]]),
            }
        )
    return pd.DataFrame(rows, index=starts.rename("week_start"))


def known_competitors(competitors: pd.DataFrame, days: pd.DatetimeIndex, max_age: int):
    """Cheapest price, median price and number of competitors, as known at the end of each day."""
    wide = competitors.pivot(index="date", columns=["sku", "competitor"], values="price")
    # The price of the day itself has age 0, so it may be repeated on the next `max_age` days.
    by_sku = wide.reindex(days).ffill(limit=max_age).T.groupby(level="sku")
    return by_sku.min().T, by_sku.median().T, by_sku.count().T


def price_features(
    daily: pd.DataFrame, competitors: pd.DataFrame, starts: pd.DatetimeIndex, config: dict
) -> pd.DataFrame:
    """Prices as known at the end of the forecast day."""
    price = daily.pivot(index="date", columns="sku", values="price").astype(float)
    cost = daily.pivot(index="date", columns="sku", values="unit_cost").astype(float)
    normal = price.rolling(config["normal_price_days"], min_periods=1).median()
    changed = price.ne(price.shift()) & price.shift().notna()
    day_number = pd.DataFrame(
        np.arange(len(price))[:, None].repeat(price.shape[1], axis=1), price.index, price.columns
    )
    since = day_number - day_number.where(changed).ffill()
    cheapest, median, stores = (
        table.reindex(columns=price.columns)
        for table in known_competitors(competitors, price.index, config["competitor_max_age_days"])
    )
    parts = {
        "price": price,
        "price_vs_normal": price / normal,
        "price_vs_cheapest": price / cheapest,
        "price_vs_median": price / median,
        "n_stores": stores.fillna(0),
        "days_since_price_change": since,
        "unit_cost": cost,
    }
    forecast_days = starts - pd.Timedelta(days=1)
    tall = {}
    for name, table in parts.items():
        known = table.reindex(forecast_days).set_axis(starts.rename("week_start"))
        tall[name] = known.stack(future_stack=True)
    return pd.concat(tall, axis=1)


def elasticity_prices(
    daily: pd.DataFrame, starts: pd.DatetimeIndex, first_test_day: pd.Timestamp
) -> pd.DataFrame:
    """The price of each week in hindsight, to estimate elasticity. Never a forecast feature.

    With several listed prices in a week, their geometric mean is used. A week before
    `first_test_day` never uses a price seen on or after that day: without a next price it keeps the
    last one. Before the first sale the price is unknown and stays empty. For validation folds, call
    this again with the first day of the fold.
    """
    seen = daily[daily["price_seen"] & daily["price"].notna()]
    rows = []
    for sku, part in seen.sort_values("date").groupby("sku"):
        dates, logs = part["date"].to_numpy(), np.log(part["price"].to_numpy(dtype=float))
        for start in starts:
            end = start + pd.Timedelta(days=WEEK)
            stop = len(dates)
            if start < first_test_day:
                stop = np.searchsorted(dates, first_test_day.to_datetime64())
            low = np.searchsorted(dates, start.to_datetime64())
            high = min(np.searchsorted(dates, end.to_datetime64()), stop)
            if high > low:
                middle = carried = logs[low:high].mean()
            else:
                carried = logs[low - 1] if low else np.nan
                following = logs[high] if high < stop else carried
                middle = (carried + following) / 2
            rows.append((start, sku, high > low, np.exp(middle), np.exp(carried)))
    columns = ["week_start", "sku", "price_seen_in_week", "price_elasticity", "price_carry_forward"]
    return pd.DataFrame(rows, columns=columns).set_index(["week_start", "sku"])


def build_features(
    daily: pd.DataFrame, competitors: pd.DataFrame, items: pd.DataFrame, calendar: dict,
    config: dict,
) -> pd.DataFrame:  # fmt: skip
    """One row per product and full week, with keys, outcomes and features."""
    days = pd.DatetimeIndex(np.sort(daily["date"].unique()))
    starts = week_starts(days)
    first_test_day = starts[-config["test_weeks"]]
    sales = weekly_sales(daily, starts)
    table = sales.stack(level="sku", future_stack=True)
    table = table.join(sales_history(sales, config))
    table = table.join(price_features(daily, competitors, starts, config))
    table = table.join(elasticity_prices(daily, starts, first_test_day))
    table = table.join(calendar_features(starts, calendar, config), on="week_start").reset_index()
    table = table.merge(items[["sku", "category", "date_added"]], on="sku", validate="m:1")
    table["price_seen_in_week"] = table["price_seen_in_week"].eq(True)
    table["forecast_day"] = table["week_start"] - pd.Timedelta(days=1)
    table["age_days"] = (table["week_start"] - table["date_added"]).dt.days
    table["is_test"] = table["week_start"] >= first_test_day
    table["usable"] = table["available_days"] >= config["minimum_available_days"]
    table = table[[*KEYS, *OUTCOMES, *FEATURES]]
    return table.sort_values(["week_start", "sku"], ignore_index=True)


def summary(table: pd.DataFrame, daily: pd.DataFrame) -> pd.DataFrame:
    """What was left out and why, as counts."""
    good = is_available(daily)
    in_weeks = daily["date"] >= table["week_start"].min()
    units = daily["units_counter"].fillna(0) + daily["units_online"].fillna(0)
    out = ~table["usable"]
    train = table[~table["is_test"]]
    unseen = train["usable"] & ~train["price_seen_in_week"]
    empty = train["usable"] & train["price_elasticity"].isna()
    rows = [
        ("SKU-days before the first full week", (~in_weeks).sum(), units[~in_weeks].sum()),
        ("SKU-days not available", (in_weeks & ~good).sum(), units[in_weeks & ~good].sum()),
        ("SKU-weeks in total", len(table), table["units"].sum()),
        ("SKU-weeks left out: too few available days", out.sum(), table.loc[out, "units"].sum()),
        ("... of these in the test period", (out & table["is_test"]).sum(),
         table.loc[out & table["is_test"], "units"].sum()),
        ("SKU-weeks usable for training", train["usable"].sum(),
         train.loc[train["usable"], "units"].sum()),
        ("SKU-weeks usable for the final test", (~out & table["is_test"]).sum(),
         table.loc[~out & table["is_test"], "units"].sum()),
        ("training weeks without a sale: elasticity price is not observed", unseen.sum(), 0),
        ("training weeks before the first seen price: no elasticity price", empty.sum(), 0),
    ]  # fmt: skip
    return pd.DataFrame(rows, columns=["what", "rows", "units"]).astype({"units": int})


def run() -> None:
    """Entry point of `pricing.cli features`."""
    names = ("sku_day", "competitor_prices", "items")
    daily, competitors, items = (pd.read_parquet(CLEAN_DIR / f"{n}.parquet") for n in names)
    config = load_config("features")
    table = build_features(daily, competitors, items, load_config("calendar"), config)
    table.to_parquet(CLEAN_DIR / "features.parquet", index=False)
    counts = summary(table, daily)
    counts.to_csv(REPORTS_DIR / "features_log.csv", index=False, lineterminator="\n")
    print(counts.to_string(index=False))
    empty = table.loc[table["usable"], list(FEATURES)].isna().sum()
    print("\nEmpty feature values in usable weeks:")
    print(empty[empty > 0].to_string())
