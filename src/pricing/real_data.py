"""Real-data check: `python -m pricing.real_data`.

Runs the project's own feature, forecast and elasticity code on the Kaggle orders. Nobody knows the
true elasticity there, so estimates can only be judged by sign, size and interval. The orders hold
no stock, cost or competitor prices. The file must be downloaded by hand, see README.md.
"""

from pathlib import Path

import numpy as np
import pandas as pd

from pricing.config import load_config
from pricing.features.features import WEEK, build_features, week_starts
from pricing.models import elasticity as el
from pricing.models import forecast as fc
from pricing.models.run import add_bands, score_forecasts
from pricing.paths import REFERENCE_DIR, REPORTS_DIR

COLUMNS = {
    "created_at": "date",
    "sku": "sku",
    "price": "price",
    "qty_ordered": "quantity",
    "category_name_1": "category",
}
# Not in the orders. Boosting cannot take an empty column, so these get one constant value, from
# which no model can learn anything.
UNKNOWN = ["price_vs_cheapest", "price_vs_median", "unit_cost"]


def find_reference_file(folder: Path = REFERENCE_DIR) -> Path:
    """Return the downloaded CSV, or explain where to get it."""
    files = [p for p in folder.glob("*.csv") if p.stat().st_size > 0]
    if len(files) != 1:
        raise FileNotFoundError(
            f"Expected one non-empty CSV in {folder}, found {len(files)}. Download "
            "zusmani/pakistans-largest-ecommerce-dataset from Kaggle and put it there."
        )
    return files[0]


def find_sale_spikes(daily: pd.Series, window: int, times_median: float) -> pd.Series:
    """True on days with far more orders than the days around them."""
    # At least 1, so that a quiet period does not turn ordinary days into spikes.
    usual = daily.rolling(window, center=True, min_periods=1).median().clip(lower=1)
    return daily > times_median * usual


def load_lines(path: Path, rules: dict) -> tuple[pd.DataFrame, pd.DataFrame, pd.Series]:
    """Clean order lines of all categories, a log of what was removed, and lines per day."""
    lines = pd.read_csv(path, usecols=list(COLUMNS), dtype=str, encoding_errors="replace")
    lines = lines.rename(columns=COLUMNS)
    lines["date"] = pd.to_datetime(lines["date"], format="%m/%d/%Y", errors="coerce")
    for column in ("price", "quantity"):
        lines[column] = pd.to_numeric(lines[column], errors="coerce")
    per_day = lines.groupby("date").size()
    per_day = per_day.reindex(pd.date_range(per_day.index.min(), per_day.index.max()), fill_value=0)
    log = []

    def keep(step: str, test, reason: str) -> None:
        nonlocal lines
        good = test(lines)
        log.append({"step": step, "rows_in": len(lines), "removed": int((~good).sum()),
                    "rows_out": int(good.sum()), "reason": reason})  # fmt: skip
        lines = lines[good]

    keep("blank rows", lambda t: t.notna().any(axis=1), "completely empty lines")
    keep("missing key", lambda t: t["date"].notna() & t["sku"].notna(), "no date or SKU")
    keep("bad numbers", lambda t: t["price"].gt(0) & t["quantity"].gt(0),
         "price or quantity missing, zero or negative")  # fmt: skip
    keep("bulk orders", lambda t: t["quantity"] <= rules["max_line_quantity"],
         f"more than {rules['max_line_quantity']} units in one line")  # fmt: skip
    keep("no category", lambda t: t["category"].notna()
         & ~t["category"].isin(rules["not_a_category"]), "unknown or 'Others'")  # fmt: skip
    return lines.reset_index(drop=True), pd.DataFrame(log), per_day


def eligible_products(lines: pd.DataFrame, starts: pd.DatetimeIndex, rules: dict) -> pd.DataFrame:
    """Per week (rows) and product (columns): enough orders and prices BEFORE that week?"""
    # Orders before the first full week count as week -1, so they are past for week 0.
    week = (lines["date"] - starts[0]).dt.days // WEEK
    lines = lines.assign(week=week)
    span = range(int(week.min()), len(starts))

    def by_week(rows: pd.DataFrame, how: str, column: str = "price") -> pd.DataFrame:
        return rows.pivot_table(index="week", columns="sku", values=column, aggfunc=how).reindex(
            span
        )

    ordered = lines.sort_values("date")
    count = by_week(lines, "size").fillna(0).cumsum()
    prices = by_week(ordered.drop_duplicates(["sku", "price"]), "size").fillna(0).cumsum()
    weeks = by_week(lines.drop_duplicates(["sku", "week"]), "size").fillna(0).cumsum()
    ratio = by_week(lines, "max").cummax().ffill() / by_week(lines, "min").cummin().ffill()
    need = rules["product"]
    good = (
        (count >= need["min_order_lines"])
        & (prices >= need["min_prices"])
        & (weeks >= need["min_weeks_with_orders"])
        & (ratio <= need["max_price_ratio"])
    )
    good = good.shift(1, fill_value=False)
    return good.loc[0:].set_axis(starts.rename("week_start"))


def daily_table(lines: pd.DataFrame, days: pd.DatetimeIndex) -> pd.DataFrame:
    """The project's SKU-day table. A product counts as on sale from its first order on.

    There is no stock file, so a day without orders is taken as zero demand. Weeks long after the
    last order are left out later. Cancelled orders stay: the customer did want the product.
    """
    by_day = lines.groupby(["date", "sku"]).agg(
        units=("quantity", "sum"), price=("price", "median")
    )
    grid = pd.MultiIndex.from_product([days, sorted(lines["sku"].unique())], names=["date", "sku"])
    daily = by_day.reindex(grid)
    seen = daily["price"].notna()
    daily["price"] = daily.groupby(level="sku")["price"].ffill()
    daily["units"] = daily["units"].fillna(0).where(daily["price"].notna())
    return daily.assign(
        price_seen=seen, status="open", ran_out_during_day=False, stock_count_ok=True,
        pos_export_missing=False, unit_cost=np.nan,
    ).reset_index()  # fmt: skip


def weekly_table(
    lines: pd.DataFrame, days: pd.DatetimeIndex, rules: dict, features: dict
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Features from the project's own code, usable only where past orders qualify the product."""
    starts = week_starts(days)
    good = eligible_products(lines, starts, rules)
    lines = lines[lines["sku"].isin(good.columns[good.any()])]
    first = lines.groupby("sku", as_index=False).agg(
        category=("category", "first"), date_added=("date", "min")
    )
    calendar = {
        "events": {k: rules[k] for k in ("ramadan_start", "eid_ul_fitr", "eid_ul_adha")},
        "closed_days": [],
        "online_sale_days": [],  # only known from the orders themselves, so never a feature
    }
    no_competitors = pd.DataFrame(
        {"date": days[:1], "sku": first["sku"].iloc[:1], "competitor": "none", "price": np.nan}
    )
    table = build_features(daily_table(lines, days), no_competitors, first, calendar, features)
    table[UNKNOWN] = 1.0
    tall = good.stack().rename("eligible").reset_index()
    table = table.merge(tall, on=["week_start", "sku"], how="left", validate="1:1")
    recent = table["units_mean_13w"].gt(0)  # still selling, as far as known on the forecast day
    table["on_sale"] = table["usable"] & recent
    table["usable"] = table["on_sale"] & table["eligible"]
    return table, good


def elasticity_rows(
    table: pd.DataFrame, good: pd.DataFrame, lines: pd.DataFrame, per_day: pd.Series, rules: dict,
    config: dict,
) -> pd.DataFrame:  # fmt: skip
    """All training weeks between first and last order of products that qualify before the test."""
    first_test = table.loc[table["is_test"], "week_start"].min()
    train = lines[lines["date"] < first_test]
    last = train.groupby("sku")["date"].max()
    chosen = good.columns[good.loc[first_test]]
    rows = table[table["sku"].isin(chosen)].copy()
    rows["usable"] = rows["on_sale"] & (rows["week_start"] <= rows["sku"].map(last))
    spike = rules["sale_spike"]
    sale = find_sale_spikes(per_day, spike["window_days"], spike["times_median"])
    week = rows["week_start"].drop_duplicates()
    sale_days = {w: int(sale.loc[w : w + pd.Timedelta(days=WEEK - 1)].sum()) for w in week}
    rows["sale_days"] = rows["week_start"].map(sale_days)
    rows["price_vs_median"] = rows["price"]  # makes the competitor column constant, so it drops out
    rows = el.elasticity_table(rows, config, [])
    size = rows.groupby("category")["sku"].nunique()
    enough = size.index[size >= rules["min_products_per_category"]]
    return rows[rows["category"].isin(enough)].reset_index(drop=True)


def describe(estimates: pd.DataFrame) -> pd.DataFrame:
    """What can be said when the true effect is not known."""
    return estimates.assign(
        clearly_negative=estimates["high"] < 0,
        engine_would_hold=estimates["high"] > -1,  # its HOLD rule
    )


def check(path: Path) -> dict[str, pd.DataFrame]:
    rules, config = load_config("real_data"), load_config("models")
    seed = load_config("settings")["seed"]
    lines, log, per_day = load_lines(path, rules)
    table, good = weekly_table(lines, per_day.index, rules, load_config("features"))
    categories = sorted(table["category"].unique())

    forecasts, chosen, _ = fc.validate(table, config, categories, seed)
    train = table[~table["is_test"]]
    models = {k: fc.fit(k, train, setting, categories, seed) for k, setting in chosen.items()}
    final = fc.forecast_test(table, models, categories, list(forecasts.columns))
    forecasts = add_bands(pd.concat([forecasts, final], ignore_index=True), config["volume_bands"])

    rows = elasticity_rows(table, good, lines, per_day, rules, config["elasticity"])
    usable = table[table["usable"]]
    size = [
        ("order lines used", int(log["rows_out"].iloc[-1])),
        ("products that qualify at any time", table["sku"].nunique()),
        ("SKU-weeks to train on", int((~usable["is_test"]).sum())),
        ("SKU-weeks in the final 9 weeks", int(usable["is_test"].sum())),
        ("products in the final 9 weeks", usable.loc[usable["is_test"], "sku"].nunique()),
        ("units in the final 9 weeks", int(usable.loc[usable["is_test"], "units"].sum())),
        ("SKU-weeks for elasticity", len(rows)),
        ("products for elasticity", rows["sku"].nunique()),
        ("share of elasticity weeks without an order", round((rows["units"] == 0).mean(), 3)),
    ]
    # A group without a single unit has no WAPE or bias: blank, not infinite.
    scores = score_forecasts(forecasts, fc.MODELS).replace([np.inf, -np.inf], np.nan)
    return {
        "real_data_log": log,
        "real_data_size": pd.DataFrame(size, columns=["what", "value"], dtype=object),
        "real_data_forecast": scores,
        "real_data_elasticity": describe(el.category_estimates(rows, config["elasticity"])),
    }


def main() -> None:
    result = check(find_reference_file())
    for name, table in result.items():
        table.to_csv(
            REPORTS_DIR / f"{name}.csv", index=False, float_format="%.4f", lineterminator="\n"
        )
    for name in ("real_data_log", "real_data_size"):
        print(f"\n{result[name].to_string(index=False)}")
    scores = result["real_data_forecast"]
    for value in ("wape", "bias"):
        wide = scores.pivot_table(index=["period", "view", "group"], columns="model", values=value)
        print(f"\n{value}:\n{wide[fc.MODELS].round(3).to_string()}")
    columns = ["version", "category", "products", "sku_weeks", "raw", "estimate", "low", "high",
               "clearly_negative", "engine_would_hold"]  # fmt: skip
    print(f"\n{result['real_data_elasticity'][columns].round(2).to_string(index=False)}")


if __name__ == "__main__":
    main()
