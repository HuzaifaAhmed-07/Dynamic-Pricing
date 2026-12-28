"""The Phase 2 gate on the frozen dataset. Skipped on a computer without the data."""

import pandas as pd
import pytest

from pricing.clean.run import clean
from pricing.config import load_config
from pricing.evaluate.cleaning import CLEAN_TABLES, TRUE_TABLES, score
from pricing.paths import RAW_DIR
from pricing.simulate.report import fingerprints
from pricing.simulate.run import MANIFEST, SIMULATED_FILES
from pricing.simulate.truth import TRUTH_DIR

pytestmark = pytest.mark.skipif(
    not (RAW_DIR / "pos").is_dir() or not (TRUTH_DIR / "ledger.parquet").is_file(),
    reason="the frozen dataset is not on this computer; run `pricing.cli generate`",
)


@pytest.fixture(scope="module")
def result():
    return clean(RAW_DIR, load_config("clean"), load_config("calendar"), load_config("settings"))


@pytest.fixture(scope="module")
def table(result):
    true = {name: pd.read_parquet(TRUTH_DIR / f"{name}.parquet") for name in TRUE_TABLES}
    true["products"] = pd.read_csv(TRUTH_DIR / "products.csv", dtype={"sku": str})
    log = pd.read_csv(TRUTH_DIR / "error_log.csv", dtype=str)
    return score({n: result.tables[n] for n in CLEAN_TABLES}, true, log, RAW_DIR)


def test_gate(table):
    judged = table[table["gate"] != ""]
    assert len(judged) == 4
    assert (judged["gate"] == "PASS").all(), judged.to_string()


def test_stockout_precision_and_recall_are_reported(table):
    measures = set(table["measure"])
    assert {"any stock-out: precision", "any stock-out: recall"} <= measures


def test_raw_files_are_unchanged(result):
    assert fingerprints(RAW_DIR, SIMULATED_FILES).equals(pd.read_csv(MANIFEST))


def test_every_row_is_accounted_for(result):
    """The rows left after one step are the rows that enter the next."""
    steps = result.log.step_table()
    assert (steps["rows_in"] - steps["removed"] == steps["rows_out"]).all()
    for source, part in steps.groupby("source", sort=False):
        assert (part["rows_in"].iloc[1:].values == part["rows_out"].iloc[:-1].values).all(), source
    last = steps.groupby("source")["rows_out"].last()
    tables = {"pos": "pos_lines", "online": "online_lines", "stock": "stock",
              "purchases": "purchases", "competitors": "competitor_prices"}  # fmt: skip
    for source, name in tables.items():
        assert last[source] == len(result.tables[name])


def test_sku_day_table_is_complete(result):
    daily = result.tables["sku_day"]
    assert len(daily) == 60 * 730
    assert not daily.duplicated(["date", "sku"]).any()
    assert set(daily["status"]) == {"open", "stockout", "closed", "missing_export"}
    assert not (daily["ran_out_during_day"] & daily["no_stock_all_day"]).any()


def test_no_sale_lands_on_a_closed_day(result):
    closed = pd.to_datetime(load_config("calendar")["closed_days"])
    for name in ("pos_lines", "online_lines"):
        assert not result.tables[name]["date"].isin(closed).any()


def test_every_typo_correction_shows_old_and_new(result):
    fixes = result.log.corrections()
    assert fixes[["file", "line", "old", "new"]].notna().all().all()
    assert (fixes["old"] != fixes["new"]).all()
