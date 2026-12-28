"""Read the shop's raw files as text, without repairing anything."""

import csv
import io
from pathlib import Path

import pandas as pd

# Both till programs, translated to one set of names.
LAYOUTS = {
    "Bill No": {
        "Bill No": "bill_no", "Date": "date_text", "Time": "time_text", "Item Code": "code",
        "Item Name": "name", "Qty": "quantity", "Rate": "rate", "Disc": "discount",
        "Amount": "amount", "Payment": "payment", "Salesman": "salesman",
    },
    "InvoiceNo": {
        "InvoiceNo": "bill_no", "InvoiceDateTime": "date_text", "Barcode": "code",
        "Description": "name", "Quantity": "quantity", "UnitPrice": "rate",
        "DiscPct": "discount_percent", "NetTotal": "amount", "PayMode": "payment",
        "User": "salesman",
    },
}  # fmt: skip
POS_TEXT = [
    "bill_no", "date_text", "time_text", "code", "name", "quantity", "rate", "discount",
    "discount_percent", "amount", "payment", "salesman",
]  # fmt: skip


def decode(raw: bytes) -> str:
    """UTF-8 if possible, otherwise the older Windows encoding."""
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252")


def read_pos_file(path: Path) -> pd.DataFrame:
    """Every line of one till export, also banners and subtotals, with its line number.

    `is_heading` marks everything up to and including the column names.
    """
    rows = list(csv.reader(io.StringIO(decode(path.read_bytes()), newline="")))
    header = next((i for i, row in enumerate(rows) if row and row[0] in LAYOUTS), None)
    if header is None:
        raise ValueError(f"No known column names in {path.name}")
    names = LAYOUTS[rows[header][0]]
    unknown = set(rows[header]) - set(names)
    if unknown:
        raise ValueError(f"Unknown columns in {path.name}: {sorted(unknown)}")
    columns = [names[c] for c in rows[header]]
    if any(len(row) not in (0, len(columns)) for row in rows):
        raise ValueError(f"A line of {path.name} has the wrong number of cells")
    table = pd.DataFrame([row or [""] * len(columns) for row in rows], columns=columns)
    table = table.reindex(columns=POS_TEXT, fill_value="")
    return table.assign(
        file=path.name, line=range(1, len(rows) + 1), is_heading=table.index <= header
    )


def read_pos(folder: Path) -> pd.DataFrame:
    """All till exports below each other."""
    paths = sorted(folder.glob("SalesReport_*.csv"))
    if not paths:
        raise FileNotFoundError(f"No SalesReport files in {folder}")
    return pd.concat([read_pos_file(path) for path in paths], ignore_index=True)


def read_online(path: Path) -> pd.DataFrame:
    table = pd.read_csv(path, dtype=str, keep_default_na=False)
    table.columns = [
        "order_id", "created_at", "customer", "title", "quantity", "rate", "discount", "total",
        "payment", "status", "status_updated_at",
    ]  # fmt: skip
    return table.assign(line=range(2, len(table) + 2))


def read_items(path: Path) -> pd.DataFrame:
    """The item list. Its cost and price are those of the last day, so they are not used."""
    table = pd.read_csv(path, dtype=str)
    return pd.DataFrame(
        {
            "sku": table["Item Code"],
            "barcode": table["Barcode"],
            "name": table["Item Name"],
            "category": table["Category"].str.lower().str.replace(" ", "_"),
            "date_added": pd.to_datetime(table["Date Added"], format="%d/%m/%Y"),
        }
    )


def read_stock(path: Path) -> pd.DataFrame:
    table = pd.read_excel(path, dtype={"Item Code": str})
    return pd.DataFrame(
        {
            "date": pd.to_datetime(table["Date"]),
            "sku": table["Item Code"],
            "closing": table["Closing Stock"],
            "stock_take": table["Remarks"].eq("Stock take"),
        }
    )


def read_purchases(path: Path) -> pd.DataFrame:
    table = pd.read_excel(path, dtype={"Item Code": str})
    return pd.DataFrame(
        {
            "ordered": pd.to_datetime(table["PO Date"]),
            "received": pd.to_datetime(table["Received"]),
            "sku": table["Item Code"],
            "quantity": table["Qty"],
            "unit_cost": table["Unit Cost"],
            "total_cost": table["Total Cost"],
        }
    )


def read_competitors(folder: Path) -> pd.DataFrame:
    """Simulated price history of competitors A, B and C. Really scraped prices stay apart."""
    paths = sorted(folder.glob("snapshots_*.csv"))
    if not paths:
        raise FileNotFoundError(f"No snapshots in {folder}")
    parts = [pd.read_csv(p).assign(file=p.name, line=lambda t: range(2, len(t) + 2)) for p in paths]
    table = pd.concat(parts, ignore_index=True).rename(columns=str.lower)
    return table.assign(date=pd.to_datetime(table["date"], format="%Y-%m-%d"))
