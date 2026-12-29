"""Run all cleaning steps in order: data/raw in, data/clean and reports out."""

from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from pricing.clean import read, steps
from pricing.clean.daily import build_sku_day, missing_export_days
from pricing.clean.items import match_items
from pricing.clean.log import CleaningLog
from pricing.config import load_config
from pricing.paths import CLEAN_DIR, RAW_DIR, REPORTS_DIR


@dataclass(frozen=True)
class Cleaned:
    """The clean tables by file name, the log and the lines without a product."""

    tables: dict[str, pd.DataFrame]
    log: CleaningLog
    unmatched: pd.DataFrame


def unmatched_items(pos: pd.DataFrame, items: pd.DataFrame, log: CleaningLog) -> pd.DataFrame:
    """Everything without a product, with the best guess that was not good enough.

    Till lines are listed one by one, online and competitor titles once with their row count.
    """
    lost = pos[pos["sku"].isna()].assign(source="pos", rows=1)
    columns = ["source", "file", "line", "rows", "code", "name", "quantity", "match_method",
               "best", "score", "lead"]  # fmt: skip
    parts = [part for part in (lost, *log.titles) if len(part)]
    table = pd.concat(parts or [lost], ignore_index=True).reindex(columns=columns)
    table["line"] = table["line"].astype("Int64")
    names = items.set_index("sku")["name"]
    return table.assign(best_name=table["best"].map(names)).round({"score": 1, "lead": 1})


def clean(raw_dir: Path, config: dict, calendar: dict, settings: dict) -> Cleaned:
    """Clean one raw folder. Nothing is written."""
    log = CleaningLog()
    period = settings["sales_period"]
    days = pd.date_range(period["start_date"], period["end_date"])
    closed = pd.DatetimeIndex(pd.to_datetime(calendar["closed_days"]))
    items = read.read_items(raw_dir / "catalog" / "item_list.csv")
    limits = config["items"]

    online = read.read_online(raw_dir / "online" / "orders_export.csv")
    online = steps.clean_online(online, items, config, log)

    pos = steps.remove_junk(read.read_pos(raw_dir / "pos"), log)
    pos = steps.remove_repeats(pos, log)
    pos = steps.parse_types(pos, log)
    pos = steps.remove_tests_and_voids(pos, log)
    missing = missing_export_days(pos, days, closed)  # before any bill moves to another day
    pos = steps.move_power_cut_bills(pos, config["pos"]["opening_hour"], closed, log)
    pos = steps.mark_returns(pos, log)
    products = pos["kind"] != "bill_discount"
    matched = match_items(pos[products], items, limits)
    for method, count in matched["match_method"].value_counts().items():
        log.note("pos", "item matching", len(pos), str(method), changed=count)
    pos = pd.concat([matched, pos[~products]]).sort_values(["file", "line"], ignore_index=True)
    pos = steps.fix_amounts(pos, config["typos"]["amount_tolerance"], log)
    pos = steps.fix_typos(pos, online, config["typos"], log)
    pos = steps.spread_bill_discounts(pos, log)

    stock = steps.check_stock(read.read_stock(raw_dir / "inventory" / "stock_register.xlsx"), log)
    purchases = read.read_purchases(raw_dir / "inventory" / "purchases.xlsx")
    purchases = steps.check_purchases(purchases, items, log)
    # The website's own titles are longer than the till's names and closer to a competitor's.
    names = {s: [n] for s, n in zip(items["sku"], items["name"], strict=True)}
    for title, sku in online[["title", "sku"]].dropna().drop_duplicates().values:
        names[sku].append(title)
    snapshots = read.read_competitors(raw_dir / "competitors")
    competitors = steps.clean_competitors(snapshots, names, limits, log)

    unmatched = unmatched_items(pos, items, log)
    for source, lines, amount in (("pos", pos, "amount"), ("online", online, "total")):
        lost = lines[lines["sku"].isna()]
        log.note(source, "SKU-day table", len(lines),
                 f"no product, so not in sku_day: {lost['quantity'].sum():.0f} units, "
                 f"Rs. {lost[amount].sum():,.0f}", changed=len(lost))  # fmt: skip
    pos = pos.drop(columns=["best", "score", "lead"])
    daily = build_sku_day(pos, online, stock, purchases, items, days, closed, missing)
    tables = {
        "pos_lines": pos, "online_lines": online, "items": items, "stock": stock,
        "purchases": purchases, "competitor_prices": competitors, "sku_day": daily,
    }  # fmt: skip
    return Cleaned(tables, log, unmatched)


def run() -> None:
    """Entry point of `pricing.cli clean`."""
    result = clean(RAW_DIR, load_config("clean"), load_config("calendar"), load_config("settings"))
    CLEAN_DIR.mkdir(parents=True, exist_ok=True)
    REPORTS_DIR.mkdir(exist_ok=True)
    for name, table in result.tables.items():
        table.to_parquet(CLEAN_DIR / f"{name}.parquet", index=False)
    reports = {
        "cleaning_log": result.log.step_table(),
        "cleaning_corrections": result.log.corrections(),
        "unmatched_items": result.unmatched,
    }
    for name, table in reports.items():
        table.to_csv(REPORTS_DIR / f"{name}.csv", index=False, lineterminator="\n")
    print(reports["cleaning_log"].to_string(index=False))
    print(result.tables["sku_day"]["status"].value_counts().to_string())
