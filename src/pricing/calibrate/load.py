"""Load and clean the reference orders (Pakistan's Largest E-Commerce Dataset)."""

from pathlib import Path
from typing import Any

import pandas as pd

from pricing.paths import REFERENCE_DIR

COLUMNS = {
    "status": "status",
    "created_at": "date",
    "sku": "sku",
    "price": "price",
    "qty_ordered": "quantity",
    "increment_id": "order_id",
    "category_name_1": "category",
    "discount_amount": "discount",
    "payment_method": "payment",
}


def find_reference_file(folder: Path = REFERENCE_DIR) -> Path:
    """Return the downloaded CSV, or explain where to get it."""
    files = [p for p in folder.glob("*.csv") if p.stat().st_size > 0]
    if len(files) != 1:
        raise FileNotFoundError(
            f"Expected one non-empty CSV in {folder}, found {len(files)}. Download "
            "zusmani/pakistans-largest-ecommerce-dataset from Kaggle and put it there."
        )
    return files[0]


def group_of(values: pd.Series, groups: dict[str, list[str]]) -> pd.Series:
    """Map each value to its group name; missing when it belongs to none."""
    lookup = {value: name for name, members in groups.items() for value in members}
    return values.map(lookup)


def load_orders(
    path: Path, settings: dict[str, Any]
) -> tuple[pd.DataFrame, pd.DataFrame, pd.Timestamp, pd.Timestamp]:
    """Return clean order lines for the chosen category, a log, and the dataset's date range."""
    lines = pd.read_csv(path, usecols=list(COLUMNS), dtype=str, encoding_errors="replace")
    lines = lines.rename(columns=COLUMNS)
    log = []

    def keep(step: str, good: pd.Series, reason: str) -> None:
        nonlocal lines
        log.append(
            {"step": step, "rows_in": len(lines), "removed": int((~good).sum()), "reason": reason}
        )
        lines = lines[good]

    keep("blank rows", lines.notna().any(axis=1), "completely empty lines at the end of the file")
    lines = lines.assign(
        date=pd.to_datetime(lines["date"], format="%m/%d/%Y", errors="coerce"),
        **{c: pd.to_numeric(lines[c], errors="coerce") for c in ("price", "quantity", "discount")},
    )
    first_day, last_day = lines["date"].min(), lines["date"].max()
    category = settings["category"]
    keep("category", lines["category"].eq(category), f"not in {category}")
    keep("missing key", lines[["date", "sku", "order_id"]].notna().all(axis=1), "no date, SKU, id")
    keep("bad quantity", lines["quantity"].gt(0), "quantity missing or not positive")
    keep("bad price", lines["price"].gt(0), "price missing, zero or negative")

    lines = lines.assign(
        outcome=group_of(lines["status"], settings["status_groups"]),
        payment_type=group_of(lines["payment"], settings["payment_groups"]).fillna("prepaid"),
    )
    return lines.reset_index(drop=True), pd.DataFrame(log), first_day, last_day
