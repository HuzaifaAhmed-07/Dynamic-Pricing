"""Export the shop's records as its own programs would write them, still without mistakes.

Every table has an `_id` column that links it to the answer key. It is removed when a file is
written.
"""

import csv
import io
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from openpyxl import Workbook

from pricing.simulate.shop import Shop
from pricing.simulate.world import World

NEW_TILL = pd.Timestamp("2026-03-01")  # the shop "upgraded its software"
UTC_OFFSET = pd.Timedelta(hours=5)  # Pakistan has no summer time
POS_HEADERS = {
    1: ["Bill No", "Date", "Time", "Item Code", "Item Name", "Qty", "Rate", "Disc", "Amount",
        "Payment", "Salesman"],
    2: ["InvoiceNo", "InvoiceDateTime", "Barcode", "Description", "Quantity", "UnitPrice",
        "DiscPct", "NetTotal", "PayMode", "User"],
}  # fmt: skip
STATUS = {
    "completed": "Delivered", "cancelled": "Cancelled", "refused": "Refused", "returned": "Returned"
}  # fmt: skip


@dataclass(frozen=True)
class Exports:
    """The shop's tables before they are written. `pos` is not yet formatted as text."""

    pos: pd.DataFrame
    online: pd.DataFrame
    stock: pd.DataFrame
    purchases: pd.DataFrame
    items: pd.DataFrame
    snapshots: pd.DataFrame


def pos_table(ledger: pd.DataFrame, products: pd.DataFrame) -> pd.DataFrame:
    """Counter lines with bill numbers, codes and names, in the order they were entered."""
    pos = ledger[ledger["channel"] == "counter"].reset_index(drop=True)
    pos["layout"] = np.where(pos["date"] < NEW_TILL, 1, 2)
    sales = pos[pos["kind"] == "sale"].drop_duplicates("bill")
    number = sales.groupby("layout").cumcount()
    text = np.where(
        sales["layout"] == 1,
        (20451 + number).astype(str),
        "INV-" + (number + 1).astype(str).str.zfill(5),
    )
    numbers = dict(zip(sales["bill"], text, strict=True))
    original = pos["returned_bill"].map(numbers)
    pos["bill_no"] = pos["bill"].map(numbers).where(pos["kind"] == "sale", "R-" + original)
    items = products.set_index("sku")
    pos["code"] = pos["sku"].where(pos["layout"] == 1, pos["sku"].map(items["barcode"]))
    pos["name"] = pos["sku"].map(items["pos_name"])
    pos["month"] = pos["date"].dt.strftime("%Y-%m")
    pos = pos.rename(columns={"line_id": "_id", "time": "when"})
    return pos[
        "_id month layout kind bill_no when sku code name quantity rate discount net payment "
        "salesman".split()
    ]


def online_table(ledger: pd.DataFrame, products: pd.DataFrame) -> pd.DataFrame:
    """Online orders. The website stores time in UTC."""
    online = ledger[ledger["channel"] == "online"].reset_index(drop=True)
    titles = products.set_index("sku")["model"]
    number = online.groupby("bill", sort=False).ngroup() + 1001
    # Any hour of the day: the status is updated when the courier reports back.
    updated = online["outcome_date"] + pd.to_timedelta(9 * 60 + number * 37 % 720, unit="m")
    updated = np.maximum(updated, online["time"] + pd.Timedelta(minutes=20))
    stamp = "%Y-%m-%dT%H:%M:%SZ"
    return pd.DataFrame(
        {
            "_id": online["line_id"],
            "Order ID": "WEB-" + number.astype(str),
            "Created At": (online["time"] - UTC_OFFSET).dt.strftime(stamp),
            "Customer": online["customer"],
            "Product Title": online["sku"].map(titles),
            "Quantity": online["quantity"],
            "Unit Price": online["rate"],
            "Discount": online["discount"],
            "Total": online["net"],
            "Payment": online["payment"],
            "Status": online["outcome"].map(STATUS),
            "Status Updated At": (updated - UTC_OFFSET).dt.strftime(stamp),
        }
    )


def stock_table(world: World, shop: Shop) -> pd.DataFrame:
    """The daily stock register, written on open days only."""
    stock = shop.stock[~shop.stock["date"].isin(world.days[world.closed])]
    names = world.products.set_index("sku")["pos_name"]
    return pd.DataFrame(
        {
            "_id": [f"S{i:06d}" for i in stock.index],
            "Date": stock["date"].dt.date,
            "Item Code": stock["sku"],
            "Item Name": stock["sku"].map(names),
            "Opening": stock["opening"],
            "In": stock["in"],
            "Out": stock["out"],
            "Closing": stock["closing"],
            "Remarks": "",
        }
    ).reset_index(drop=True)


def purchases_table(world: World, shop: Shop) -> pd.DataFrame:
    """Deliveries from suppliers with the cost paid."""
    bought = shop.purchases
    names = world.products.set_index("sku")["pos_name"]
    supplier = bought["sku"].str[1].astype(int) % 4 + 1
    return pd.DataFrame(
        {
            "_id": [f"P{i:05d}" for i in bought.index],
            "PO Date": bought["ordered"].dt.date,
            "Received": bought["received"].dt.date,
            "Supplier": "Supplier " + supplier.astype(str),
            "Item Code": bought["sku"],
            "Item Name": bought["sku"].map(names),
            "Qty": bought["quantity"],
            "Unit Cost": bought["cost"],
            "Total Cost": bought["quantity"] * bought["cost"],
        }
    )


def items_table(world: World) -> pd.DataFrame:
    """The shop's item list as it was on the last day."""
    products = world.products
    added = pd.Timestamp("2023-02-01") + pd.to_timedelta(
        [int(code[-7:-1]) % 600 for code in products["barcode"]], unit="D"
    )
    return pd.DataFrame(
        {
            "_id": products["sku"],
            "Item Code": products["sku"],
            "Barcode": products["barcode"],
            "Item Name": products["pos_name"],
            "Category": products["category"].str.replace("_", " ").str.title(),
            "Cost Price": world.cost[-1].astype(int),
            "Sale Price": world.price[-1].astype(int),
            "Date Added": added.strftime("%d/%m/%Y"),
        }
    )


def snapshots_table(world: World) -> pd.DataFrame:
    """Daily competitor prices, simulated. Shops are called A, B and C, never a real name."""
    parts = []
    for name, prices in world.competitors.items():
        for i in np.flatnonzero(~np.isnan(prices[0])):
            part = pd.DataFrame({"date": world.days, "Price": prices[:, i].astype(int)})
            parts.append(part.assign(sku=world.products["sku"].iloc[i], Competitor=name))
    table = pd.concat(parts).sort_values(["date", "Competitor", "sku"], ignore_index=True)
    models = world.products.set_index("sku")["model"]
    table["Title"] = table["sku"].map(models)
    table["Date"] = table["date"].dt.strftime("%Y-%m-%d")
    table["_id"] = [f"C{i:06d}" for i in table.index]
    return table[["_id", "Date", "Competitor", "Title", "Price"]]


def build_exports(world: World, shop: Shop) -> Exports:
    """All tables of the shop, exactly matching the ledger."""
    return Exports(
        pos=pos_table(shop.ledger, world.products),
        online=online_table(shop.ledger, world.products),
        stock=stock_table(world, shop),
        purchases=purchases_table(world, shop),
        items=items_table(world),
        snapshots=snapshots_table(world),
    )


def format_pos(pos: pd.DataFrame, layout: int) -> pd.DataFrame:
    """The text shown in a POS file, one column per header plus `_id` and `month`."""
    rows = pos[pos["layout"] == layout]
    when = rows["when"]
    shared = [rows["code"], rows["name"], rows["quantity"], rows["rate"]]
    if layout == 1:
        columns = [
            rows["bill_no"], when.dt.strftime("%d/%m/%Y"), when.dt.strftime("%H:%M"), *shared,
            rows["discount"], rows["net"], rows["payment"], rows["salesman"],
        ]  # fmt: skip
    else:
        gross = (rows["quantity"] * rows["rate"]).replace(0, 1)
        percent = (rows["discount"] / gross * 100).map("{:.2f}".format)
        columns = [
            rows["bill_no"], when.dt.strftime("%d-%b-%y %H:%M"), *shared, percent, rows["net"],
            rows["payment"], rows["salesman"],
        ]  # fmt: skip
    text = pd.DataFrame(dict(zip(POS_HEADERS[layout], columns, strict=True))).astype(str)
    return text.assign(_id=rows["_id"], month=rows["month"])


def pos_file_name(month: str) -> str:
    return f"SalesReport_{pd.Timestamp(month + '-01').strftime('%b-%Y')}.csv"


def write_csv(path: Path, rows: list[list[Any]], encoding: str = "utf-8") -> None:
    """Write rows as Excel would, with the same bytes on every computer."""
    path.parent.mkdir(parents=True, exist_ok=True)
    buffer = io.StringIO(newline="")
    csv.writer(buffer, lineterminator="\r\n").writerows(rows)
    path.write_bytes(buffer.getvalue().encode(encoding))


def write_xlsx(path: Path, table: pd.DataFrame, sheet: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    book = Workbook(write_only=True)
    page = book.create_sheet(sheet)
    page.append(list(table.columns))
    for row in table.itertuples(index=False):
        page.append([None if value == "" else value for value in row])
    book.save(path)


def visible(table: pd.DataFrame) -> pd.DataFrame:
    """Without internal columns."""
    return table.drop(columns=[c for c in table.columns if c.startswith("_")])


def table_rows(table: pd.DataFrame) -> list[list[Any]]:
    return [list(table.columns), *table.values.tolist()]


def write_exports(
    exports: Exports,
    folder: Path,
    pos_files: dict[str, tuple[list[list[str]], str]] | None = None,
) -> None:
    """Write data/raw. `pos_files` replaces the plain POS files: name to (rows, encoding)."""
    if pos_files is None:
        pos_files = {}
        for layout, headers in POS_HEADERS.items():
            for month, part in format_pos(exports.pos, layout).groupby("month"):
                pos_files[pos_file_name(month)] = (table_rows(part[headers]), "utf-8")
    for name, (rows, encoding) in pos_files.items():
        write_csv(folder / "pos" / name, rows, encoding)
    write_csv(folder / "online" / "orders_export.csv", table_rows(visible(exports.online)))
    write_csv(folder / "catalog" / "item_list.csv", table_rows(visible(exports.items)))
    write_xlsx(folder / "inventory" / "stock_register.xlsx", visible(exports.stock), "Stock")
    write_xlsx(folder / "inventory" / "purchases.xlsx", visible(exports.purchases), "Purchases")
    snapshots = visible(exports.snapshots)
    for month, part in snapshots.groupby(snapshots["Date"].str[:7]):
        write_csv(folder / "competitors" / f"snapshots_{month}.csv", table_rows(part))
