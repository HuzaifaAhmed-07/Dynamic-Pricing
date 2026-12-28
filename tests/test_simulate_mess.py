"""Section 5 of docs/DATA_SPEC.md: checks on the messy files before they are frozen."""

import csv
import re

import pandas as pd
import pytest
from openpyxl import load_workbook

from pricing.config import load_config
from pricing.paths import CONFIG_DIR
from pricing.simulate import run as run_module
from pricing.simulate.export import build_exports
from pricing.simulate.report import fingerprints
from pricing.simulate.run import SIMULATED_FILES, generate

MESS = load_config("mess")


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    folder = tmp_path_factory.mktemp("first")
    return folder, *generate(42, folder / "raw", folder / "key")


@pytest.fixture(scope="module")
def pos_rows(built):
    """File name to rows, decoded the way each file was really written."""
    files = {}
    for path in sorted((built[0] / "raw" / "pos").glob("*.csv")):
        raw = path.read_bytes()
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            text = raw.decode("cp1252")
        files[path.name] = list(csv.reader(text.splitlines()))
    return files


@pytest.fixture(scope="module")
def data_rows(pos_rows):
    """Data lines only: no banner, header, subtotal or page rows."""
    rows = []
    for name, lines in pos_rows.items():
        width = len(lines[3])
        for line in lines[4:]:
            if line[0] and not line[0].startswith("Page "):
                assert len(line) == width
                rows.append((name, *line) if width == 11 else (name, line[0], *re.split(
                    " ", line[1]), *line[2:]))  # fmt: skip
    names = "file bill date time code name quantity rate disc amount payment user".split()
    return pd.DataFrame(rows, columns=names)


def test_same_seed_gives_identical_files(built, tmp_path):
    generate(42, tmp_path / "raw", tmp_path / "key")
    first = fingerprints(built[0] / "raw", SIMULATED_FILES)
    assert len(first) == 24 + 24 + 4
    pd.testing.assert_frame_equal(first, fingerprints(tmp_path / "raw", SIMULATED_FILES))
    log = "error_log.csv"
    assert (built[0] / "key" / log).read_bytes() == (tmp_path / "key" / log).read_bytes()


def test_injected_rates_match_the_settings(built):
    rates = built[3].rates.set_index("error_type")
    configured = {**MESS["rates"]}
    configured |= {k: v for k, v in MESS["counts"].items()}
    assert set(rates.index) == set(configured)
    for name, value in configured.items():
        row = rates.loc[name]
        wanted = value * row["base"] if value < 1 else value
        assert row["injected"] == pytest.approx(wanted, rel=0.2), name


def test_error_log_agrees_with_the_planned_counts(built):
    mess = built[3]
    counts = mess.log["error_type"].value_counts()
    rates = mess.rates.set_index("error_type")["injected"]
    one_row_per_error = """unlinked_return test_bill misc_item missing_code quantity_typo rate_typo
        wrong_amount name_variant lost_leading_zero price_format wrong_stock missing_snapshot_day
        competitor_title windows_1252_file""".split()
    for name in one_row_per_error:
        assert counts[name] == rates[name], name


def test_errors_are_really_in_the_files(built, data_rows, pos_rows):
    """Counted from the files alone, without the log."""
    rates = built[3].rates.set_index("error_type")["injected"]
    content = data_rows.columns[1:].tolist()
    once = data_rows.drop_duplicates(content)
    copies = (built[3].log["error_type"] == "exact_duplicate").sum()
    assert len(data_rows) - len(once) == copies
    assert (once["name"] == "TEST").sum() == rates["test_bill"]
    assert (once["name"] == "MISC ITEM").sum() == rates["misc_item"]
    assert (once["name"] == "BILL DISCOUNT").sum() == rates["bill_discount"]
    assert once.loc[once["payment"] == "VOID", "bill"].nunique() == rates["void_bill"]
    assert once["bill"].str.startswith("SR-").sum() == rates["unlinked_return"]
    styled = once["rate"].str.contains(r"[^\d]", regex=True)
    assert styled.sum() == rates["price_format"]
    scientific = data_rows[data_rows["code"].str.contains("E", regex=False)]
    assert scientific["file"].nunique() == rates["scientific_barcode_file"]
    repeated = data_rows[data_rows.duplicated(content, keep=False)]
    assert repeated["file"].nunique() >= rates["overlapping_file"]
    not_utf8 = 0
    for path in (built[0] / "raw" / "pos").glob("*.csv"):
        try:
            path.read_bytes().decode("utf-8")
        except UnicodeDecodeError:
            not_utf8 += 1
    assert not_utf8 == rates["windows_1252_file"]
    for lines in pos_rows.values():
        assert lines[0][0] == MESS["shop_name"]
        first_cells = [line[0] for line in lines]
        assert any(cell.startswith("Page 1 of ") for cell in first_cells)
        assert any("Sub Total" in line for line in lines)


def test_line_key_and_log_describe_the_written_files(built, pos_rows):
    folder, world, shop, mess = built
    key = pd.read_parquet(folder / "key" / "pos_lines.parquet")
    data_lines = sum(
        1 for rows in pos_rows.values() for r in rows[4:] if r[0] and r[0][:5] != "Page "
    )
    assert len(key) == data_lines
    printed = [
        pos_rows[file][line - 1] for file, line in zip(key["file"], key["line"], strict=True)
    ]
    key["bill"] = [row[0] for row in printed]
    key["amount"] = [row[-3] for row in printed]
    genuine = key[key["kind"].isin(["sale", "return"]) & ~key["is_repeat"]]
    counter = shop.ledger[shop.ledger["channel"] == "counter"].set_index("line_id")
    lost = counter["date"].isin(
        pd.to_datetime(mess.log.loc[mess.log["error_type"] == "missing_export", "original"])
    )
    assert set(genuine["row_id"]) == set(counter.index[~lost])
    assert (counter.loc[genuine["row_id"], "sku"].to_numpy() == genuine["sku"].to_numpy()).all()
    # Every amount that differs from the ledger, and every new bill number, has a log entry.
    changed = genuine[
        counter.loc[genuine["row_id"], "net"].to_numpy() != genuine["amount"].astype(int)
    ]
    types = "bill_discount follow_on_amount wrong_amount".split()
    logged = set(mess.log.loc[mess.log["error_type"].isin(types), "row_id"])
    assert len(changed) > 0
    assert set(changed["row_id"]) <= logged
    renamed = mess.log[mess.log["error_type"] == "void_bill_renumbered"]
    bills = genuine.set_index("row_id")["bill"]
    assert bills[renamed["row_id"]].tolist() == renamed["corrupted"].tolist()
    assert set(bills.index[bills.str.endswith("-A")]) == set(renamed["row_id"])


def test_short_competitor_titles_still_name_one_product(built):
    titles = [t.lower() for t in built[1].products["model"]]
    seen = built[3].exports.snapshots["Title"].str.lower().unique()
    for title in seen:
        assert sum(full.startswith(title) for full in titles) <= 1, title


def test_test_bills_do_not_split_a_real_bill(pos_rows):
    for rows in pos_rows.values():
        bills = [r[0] for r in rows[4:] if r[0] and r[0][:5] != "Page "]
        for before, test, after in zip(bills, bills[1:], bills[2:], strict=False):
            if test in ("0", "INV-00000"):
                assert before != after


def test_missing_days_are_absent_from_the_till_only(built, data_rows):
    folder, world, shop, mess = built
    old = ~data_rows["date"].str.contains("-")
    dates = pd.concat(
        [
            pd.to_datetime(data_rows.loc[old, "date"], format="%d/%m/%Y"),
            pd.to_datetime(data_rows.loc[~old, "date"], format="%d-%b-%y"),
        ]
    )
    counter = shop.ledger[shop.ledger["channel"] == "counter"]
    absent = set(counter["date"]) - set(dates)
    daily = pd.read_parquet(folder / "key" / "daily.parquet")
    marked = set(daily.loc[daily["pos_export_missing"], "date"])
    assert len(marked) == MESS["counts"]["missing_export_day"]
    assert marked <= absent


def test_raw_files_never_reveal_the_answer_key(built):
    folder = built[0] / "raw"
    hidden = re.compile(
        r"(?i)\b(true|truth|demand|elasticit\w*|expected|reference|dispersion|mispricing)\b"
        r"|\b[LSPC]\d{5,6}\b|\b[VB]-L\d+|\bT-\d{3}\b|_id"
    )
    stores = re.compile("(?i)techarc|techmatched|junaid")
    for path in [p for p in folder.rglob("*") if p.is_file()]:
        if path.suffix == ".csv":
            text = path.read_bytes().decode("cp1252", errors="replace")
        else:
            page = load_workbook(path, read_only=True).worksheets[0]
            head = page.iter_rows(max_row=500, values_only=True)
            text = "\n".join(",".join(map(str, row)) for row in head)
        assert not hidden.search(text), (path.name, hidden.search(text))
        assert not stores.search(text), path.name


def test_corruption_leaves_the_clean_exports_unchanged(built):
    _, world, shop, mess = built
    clean = build_exports(world, shop)
    ledger = shop.ledger[shop.ledger["channel"] == "counter"]
    assert clean.pos["net"].sum() == ledger["net"].sum()
    # Undo one error with the log: the answer key can repair what was broken.
    typos = mess.log[mess.log["error_type"] == "quantity_typo"]
    truth = ledger.set_index("line_id")["quantity"]
    assert truth[typos["row_id"]].astype(str).tolist() == typos["original"].tolist()


def test_stock_register_has_negative_rows_and_stock_takes(built):
    stock = built[3].exports.stock
    assert (stock["Closing Stock"] < 0).sum() > 100
    assert (stock["Remarks"] == "Stock take").sum() > 50


def test_other_seeds_also_work(tmp_path):
    """Phase 5 repeats the project on other seeds, in another folder."""
    world, shop, mess = generate(7, tmp_path / "raw", tmp_path / "key")
    assert len(mess.pos_files) == 24
    assert world.products["sku"].tolist() == pd.read_csv(
        CONFIG_DIR / "shop_products.csv", dtype=str
    )["sku"].tolist()  # fmt: skip


def test_frozen_data_is_never_replaced(monkeypatch, tmp_path, capsys):
    old = tmp_path / "pos" / "SalesReport_Dec-2024.csv"
    old.parent.mkdir()
    old.write_text("frozen")
    monkeypatch.setattr(run_module, "RAW_DIR", tmp_path)
    monkeypatch.setattr(run_module, "load_config", lambda name: {"frozen": True})
    assert run_module.run() == 1
    assert old.read_text() == "frozen"
    assert "frozen" in capsys.readouterr().err
