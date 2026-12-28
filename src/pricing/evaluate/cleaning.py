"""Score the cleaned data against the answer key. Reads the results, never changes them."""

from pathlib import Path

import pandas as pd

from pricing.paths import CLEAN_DIR, RAW_DIR, REPORTS_DIR
from pricing.simulate.truth import TRUTH_DIR

# From the Phase 2 gate in docs/PLAN.md.
MAX_UNIT_ERROR = 0.01
MIN_MATCH_RATE = 0.97
MAX_WRONG_DELETIONS = 0.005

CLEAN_TABLES = "pos_lines online_lines competitor_prices sku_day".split()
TRUE_TABLES = "ledger daily pos_lines stock".split()


def score_row(area: str, measure: str, value: float, count: str, limit: str = "",
              passed: bool | None = None) -> dict:  # fmt: skip
    gate = "" if passed is None else ("PASS" if passed else "FAIL")
    return {"area": area, "measure": measure, "value": round(float(value), 5), "count": count,
            "limit": limit, "gate": gate}  # fmt: skip


def share(area: str, measure: str, part: int, whole: int, limit: str = "",
          passed: bool | None = None) -> dict:  # fmt: skip
    return score_row(area, measure, part / whole if whole else float("nan"),
                     f"{part:,} of {whole:,}", limit, passed)  # fmt: skip


def till_key(true: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """The true values behind every line of the till files."""
    ledger = true["ledger"].set_index("line_id")
    columns = ["quantity", "rate", "net", "date"]
    return true["pos_lines"].join(ledger[columns].add_prefix("true_"), on="row_id")


def with_key(clean: dict, key: pd.DataFrame) -> pd.DataFrame:
    """Clean till lines beside their true values. Leftover print is an error."""
    lines = clean["pos_lines"].merge(
        key, on=["file", "line"], suffixes=("", "_true"), how="left", validate="1:1"
    )
    if lines["row_id"].isna().any():
        raise ValueError(f"{lines['row_id'].isna().sum()} clean lines are not sales lines")
    return lines


def score_units(clean: dict, true: dict, key: pd.DataFrame, log: pd.DataFrame) -> list[dict]:
    """Units with a product, against all units sold. `MISC ITEM` units are kept apart."""
    sales = true["ledger"][true["ledger"]["kind"] == "sale"]
    actual = int(sales["quantity"].sum())
    misc_ids = log.loc[log["error_type"] == "misc_item", "row_id"]
    misc = int(sales.loc[sales["line_id"].isin(misc_ids), "quantity"].sum())
    missing_ids = log.loc[log["error_type"] == "missing_export", "row_id"]
    missing = int(sales.loc[sales["line_id"].isin(missing_ids), "quantity"].sum())
    daily = clean["sku_day"]
    # `units` is empty on days with a missing export, so the two channels are added separately.
    found = int(daily["units_counter"].sum() + daily["units_online"].sum())
    error = found / (actual - misc) - 1
    rows = [
        score_row("units", "total units, without MISC ITEM", error,
                  f"{found:,} of {actual - misc:,}",
                  "within 1%", abs(error) <= MAX_UNIT_ERROR),
        score_row("units", "total units, everything included", found / actual - 1,
                  f"{found:,} of {actual:,}"),
        share("units", "unrecoverable: MISC ITEM", misc, actual),
        share("units", "unrecoverable: missing export days", missing, actual),
    ]  # fmt: skip
    # Errors in opposite directions cancel in a total, but not here.
    known = true["daily"].merge(daily, on=["date", "sku"], suffixes=("_true", ""))
    known = known[~known["pos_export_missing_true"]]
    gap = (known["sold_counter"] - known["units_counter"].fillna(0)).abs()
    gap += (known["sold_online"] - known["units_online"].fillna(0)).abs()
    total = int((known["sold_counter"] + known["sold_online"]).sum())
    rows.append(share("units", "units on a wrong SKU-day, exports present", int(gap.sum()), total))
    return rows


def score_matching(
    clean: dict, true: dict, key: pd.DataFrame, log: pd.DataFrame, raw_dir: Path
) -> list[dict]:
    """Correct products. A line left unmatched counts as not correct."""
    lines = with_key(clean, key)
    unnamed = lines["row_id"].isin(log.loc[log["error_type"] == "misc_item", "row_id"])
    named = lines[~unnamed]
    right = named["sku"] == named["sku_true"]
    by_name = ~named["match_method"].str.startswith("code")
    online = clean["online_lines"].sort_values("line")
    ordered = true["ledger"][true["ledger"]["channel"] == "online"].reset_index(drop=True)
    expected = pd.Series(ordered["sku"].to_numpy(), index=range(2, len(ordered) + 2))
    online_right = online["sku"].to_numpy() == expected.loc[online["line"]].to_numpy()
    good, size = int(right.sum() + online_right.sum()), len(named) + len(online)
    prices = clean["competitor_prices"]
    raw = snapshot_key(raw_dir, true["products"])
    judged = prices.merge(raw, on=["file", "line"], suffixes=("", "_true"))
    return [
        share("matching", "lines with the correct product, till and online", good, size,
              "at least 97%", good / size >= MIN_MATCH_RATE),
        share("matching", "till lines only", int(right.sum()), len(named)),
        share("matching", "till lines matched by name", int(right[by_name].sum()),
              int(by_name.sum())),
        share("matching", "till lines given a wrong product",
              int((named["sku"].notna() & ~right).sum()), len(named)),
        share("matching", "MISC ITEM lines given a product",
              int(lines[unnamed]["sku"].notna().sum()), int(unnamed.sum())),
        share("matching", "online lines only", int(online_right.sum()), len(online)),
        share("matching", "competitor rows kept with the correct product",
              int((judged["sku"] == judged["sku_true"]).sum()), len(judged)),
        share("matching", "competitor rows removed", len(raw) - len(prices), len(raw)),
    ]  # fmt: skip


def snapshot_key(raw_dir: Path, products: pd.DataFrame) -> pd.DataFrame:
    """The true product of each competitor row.

    Every day lists the same products in the same order, so the usual title at a place in that
    order is the unchanged one.
    """
    parts = []
    for path in sorted((raw_dir / "competitors").glob("snapshots_*.csv")):
        table = pd.read_csv(path)
        parts.append(table.assign(file=path.name, line=range(2, len(table) + 2)))
    table = pd.concat(parts, ignore_index=True)
    table["place"] = table.groupby("Date").cumcount()
    if table.groupby("Date").size().nunique() != 1:
        raise ValueError("Snapshot days have different numbers of rows")
    usual = table.groupby("place")["Title"].agg(lambda titles: titles.mode()[0])
    skus = usual.map(products.set_index("model")["sku"])
    return table.assign(sku=table["place"].map(skus))[["file", "line", "sku"]]


def score_rows(clean: dict, key: pd.DataFrame) -> list[dict]:
    """Rows that should be gone and rows that should still be there."""
    left = with_key(clean, key)
    genuine = key[key["kind"].isin(["sale", "return"])]
    ids = genuine["row_id"].unique()
    # Which copy of a repeated line stays does not matter, as long as one does.
    lost = int((~pd.Series(ids).isin(left["row_id"])).sum())
    repeats = int(key["is_repeat"].sum())
    extra = int(left["row_id"].duplicated().sum())
    junk = key["kind"].isin(["void", "test"])
    kept_junk = int(left["kind_true"].isin(["void", "test"]).sum())
    return [
        share("rows", "exact duplicates left", extra, repeats, "0", extra == 0),
        share("rows", "genuine rows wrongly deleted", lost, len(ids), "below 0.5%",
              lost / len(ids) < MAX_WRONG_DELETIONS),
        share("rows", "voided and test lines left", kept_junk, int(junk.sum())),
    ]  # fmt: skip


def score_values(clean: dict, true: dict, key: pd.DataFrame, log: pd.DataFrame) -> list[dict]:
    """Values of the till lines after cleaning, and how the typos were handled."""
    lines = with_key(clean, key)
    rows = []
    for name, error in (("quantity", "quantity_typo"), ("rate", "rate_typo")):
        right = lines[name] == lines[f"true_{name}"]
        typo = lines["row_id"].isin(log.loc[log["error_type"] == error, "row_id"])
        rows.append(share("values", f"{name} typos repaired", int(right[typo].sum()),
                          int(typo.sum())))  # fmt: skip
        rows.append(share("values", f"correct {name} made wrong", int((~right & ~typo).sum()),
                          int((~typo).sum())))  # fmt: skip
    size = len(lines)
    rows.append(share("values", "lines on the correct date",
                      int((lines["date"] == lines["true_date"]).sum()), size))  # fmt: skip
    # A shared bill discount cannot be put back on the exact line.
    close = (lines["amount"] - lines["true_net"]).abs() <= 1
    rows.append(share("values", "line amounts within Rs. 1", int(close.sum()), size))
    ledger = true["ledger"]
    found = lines["amount"].sum()
    for name, actual in (
        ("till revenue, exports present", key.drop_duplicates("row_id")["true_net"].sum()),
        ("till revenue, everything included",
         ledger.loc[ledger["channel"] == "counter", "net"].sum()),
    ):  # fmt: skip
        rows.append(score_row("values", name, found / actual - 1,
                              f"Rs. {found:,.0f} of {actual:,.0f}"))  # fmt: skip
    days = clean["sku_day"].merge(true["daily"], on=["date", "sku"], suffixes=("", "_true"))
    days = days[days["price"].notna()]
    exact = days["price"] == days["price_true"]
    seen = days["price_seen"]
    error = (days["price"] / days["price_true"] - 1).abs()
    rows += [
        share("values", "listed price correct, days with a sale", int(exact[seen].sum()),
              int(seen.sum())),
        share("values", "listed price correct, carried forward", int(exact[~seen].sum()),
              int((~seen).sum())),
        score_row("values", "listed price carried forward: mean error", error[~seen].mean(),
                  f"{int((~seen).sum()):,} SKU-days"),
    ]  # fmt: skip
    return rows


def precision_recall(area: str, name: str, found: pd.Series, actual: pd.Series) -> list[dict]:
    both = int((found & actual).sum())
    return [
        share(area, f"{name}: precision", both, int(found.sum())),
        share(area, f"{name}: recall", both, int(actual.sum())),
    ]


def score_status(clean: dict, true: dict) -> list[dict]:
    """Stock-outs and unusual days. A true stock-out means buyers were turned away."""
    days = clean["sku_day"].merge(true["daily"], on=["date", "sku"], suffixes=("", "_true"))
    days = days.merge(true["stock"], on=["date", "sku"])
    days = days[days["status_true"] != "closed"]
    out = days["ran_out_during_day"] | days["no_stock_all_day"]
    never = days["short"] & (days["opening"] + days["in"]).eq(0)
    rows = precision_recall("stock-outs", "any stock-out", out, days["short"])
    rows += precision_recall("stock-outs", "no stock all day", days["no_stock_all_day"], never)
    rows += precision_recall("stock-outs", "ran out during the day", days["ran_out_during_day"],
                             days["short"] & ~never)  # fmt: skip
    at_zero = days["closing"] == 0
    limit = int((at_zero & days["short"]).sum())
    rows.append(share("stock-outs", "best possible precision, from perfect counts", limit,
                      int(at_zero.sum())))  # fmt: skip
    found = set(days.loc[days["pos_export_missing"], "date"])
    actual = set(days.loc[days["pos_export_missing_true"], "date"])
    rows.append(share("days", "missing export days found", len(found & actual), len(actual)))
    rows.append(share("days", "days wrongly called missing", len(found - actual), len(found)))
    return rows


def score(clean: dict, true: dict, log: pd.DataFrame, raw_dir: Path) -> pd.DataFrame:
    """All cleaning scores in one table. `gate` is empty for numbers that are only reported."""
    key = till_key(true)
    rows = [
        *score_units(clean, true, key, log),
        *score_matching(clean, true, key, log, raw_dir),
        *score_rows(clean, key),
        *score_values(clean, true, key, log),
        *score_status(clean, true),
    ]
    return pd.DataFrame(rows)


def load_and_score() -> pd.DataFrame:
    clean = {name: pd.read_parquet(CLEAN_DIR / f"{name}.parquet") for name in CLEAN_TABLES}
    true = {name: pd.read_parquet(TRUTH_DIR / f"{name}.parquet") for name in TRUE_TABLES}
    true["products"] = pd.read_csv(TRUTH_DIR / "products.csv", dtype={"sku": str})
    log = pd.read_csv(TRUTH_DIR / "error_log.csv", dtype=str)
    return score(clean, true, log, RAW_DIR)


def run() -> int:
    """Entry point of `pricing.cli evaluate`. Fails if a gate fails."""
    table = load_and_score()
    table.to_csv(REPORTS_DIR / "cleaning_score.csv", index=False, lineterminator="\n")
    print(table.to_string(index=False))
    return int((table["gate"] == "FAIL").any())
