"""Before corruption, bills and orders must add up exactly to the ledger."""

import pandas as pd
import pytest

from pricing.simulate.export import build_exports, write_exports
from pricing.simulate.run import clear_simulated, simulate


@pytest.fixture(scope="module")
def result():
    return simulate(42)


@pytest.fixture(scope="module")
def folder(result, tmp_path_factory):
    raw = tmp_path_factory.mktemp("raw")
    write_exports(build_exports(*result), raw)
    return raw


def read_pos(folder) -> pd.DataFrame:
    """Read the clean POS files of both layouts into one table."""
    parts = []
    for path in sorted((folder / "pos").glob("*.csv")):
        table = pd.read_csv(path, dtype=str)
        new = "InvoiceNo" in table
        when = table["InvoiceDateTime"] if new else table["Date"] + " " + table["Time"]
        form = "%d-%b-%y %H:%M" if new else "%d/%m/%Y %H:%M"
        names = (
            ["InvoiceNo", "Barcode", "Quantity", "UnitPrice", "NetTotal"]
            if new
            else ["Bill No", "Item Code", "Qty", "Rate", "Amount"]
        )
        part = table[names].set_axis(["bill", "code", "quantity", "rate", "net"], axis=1)
        parts.append(part.assign(when=pd.to_datetime(when, format=form), file=path.stem))
    pos = pd.concat(parts, ignore_index=True)
    return pos.astype({"quantity": int, "rate": int, "net": int})


def test_counter_files_match_the_ledger(result, folder):
    world, shop = result
    ledger = shop.ledger[shop.ledger["channel"] == "counter"].reset_index(drop=True)
    pos = read_pos(folder).sort_values("when", kind="stable").reset_index(drop=True)
    assert pos["file"].nunique() == 24
    assert len(pos) == len(ledger)
    codes = dict(zip(world.products["barcode"], world.products["sku"], strict=True))
    pos["sku"] = pos["code"].replace(codes)
    pos["date"] = pos["when"].dt.normalize()
    keys = ["date", "sku"]
    for column in ("quantity", "net"):
        left = pos.groupby(keys)[column].sum()
        right = ledger.groupby(keys)[column].sum()
        assert left.to_dict() == right.to_dict()
    sales = ledger[ledger["kind"] == "sale"]
    assert pos.loc[~pos["bill"].str.startswith("R-"), "bill"].nunique() == sales["bill"].nunique()
    returns = pos[pos["bill"].str.startswith("R-")]
    assert (returns["quantity"] < 0).all()
    assert returns["bill"].str[2:].isin(pos["bill"]).all()


def test_online_file_matches_the_ledger(result, folder):
    world, shop = result
    ledger = shop.ledger[shop.ledger["channel"] == "online"]
    orders = pd.read_csv(folder / "online" / "orders_export.csv")
    assert len(orders) == len(ledger)
    assert orders["Order ID"].nunique() == ledger["bill"].nunique()
    created = pd.to_datetime(orders["Created At"])
    local = created.dt.tz_convert("Asia/Karachi").dt.tz_localize(None).dt.normalize()
    skus = orders["Product Title"].map(world.products.set_index("model")["sku"])
    totals = orders["Total"].groupby([local.to_numpy(), skus.to_numpy()]).sum()
    assert totals.tolist() == ledger.groupby(["date", "sku"])["net"].sum().tolist()
    assert (orders["Quantity"] * orders["Unit Price"] - orders["Discount"] == orders["Total"]).all()
    assert (pd.to_datetime(orders["Status Updated At"]) > created).all()
    assert (created.dt.date != local.dt.date).any()  # the UTC trap is really there
    names = set(world.products["pos_name"])
    assert not names & set(orders["Product Title"])


def test_stock_and_purchase_files_match(result, folder):
    world, shop = result
    stock = pd.read_excel(folder / "inventory" / "stock_register.xlsx", dtype={"Item Code": str})
    assert len(stock) == (730 - 12) * 60
    bought = pd.read_excel(folder / "inventory" / "purchases.xlsx", dtype={"Item Code": str})
    assert bought["Qty"].sum() == shop.purchases["quantity"].sum()
    open_days = shop.stock[~shop.stock["date"].isin(world.days[world.closed])]
    assert stock["Closing Stock"].tolist() == open_days["closing"].tolist()
    assert not {"In", "Out", "Opening"} & set(stock.columns)  # would give away the sales


def test_snapshots_use_letters_and_keep_gaps(result, folder):
    files = sorted((folder / "competitors").glob("snapshots_*.csv"))
    assert len(files) == 24
    table = pd.concat(map(pd.read_csv, files))
    assert set(table["Competitor"]) == {"A", "B", "C"}
    assert len(table) == 730 * result[0].products["n_stores"].sum()


def test_clearing_keeps_scraped_prices(tmp_path):
    live = tmp_path / "competitors" / "live" / "2026-12-28" / "techarc.csv"
    old = tmp_path / "competitors" / "snapshots_2024-12.csv"
    live.parent.mkdir(parents=True)
    live.write_text("real")
    old.write_text("simulated")
    clear_simulated(tmp_path)
    assert live.read_text() == "real"
    assert not old.exists()
