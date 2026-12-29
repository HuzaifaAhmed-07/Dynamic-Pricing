"""The cleaning step on the sales files in data/raw, against the tables in data/clean."""

import pandas as pd
import pytest

from pricing.clean.run import clean
from pricing.config import load_config
from pricing.paths import CLEAN_DIR, RAW_DIR, REPORTS_DIR


@pytest.fixture(scope="module")
def result():
    return clean(RAW_DIR, load_config("clean"), load_config("calendar"), load_config("settings"))


def test_cleaning_gives_the_saved_tables(result):
    for name, table in result.tables.items():
        saved = pd.read_parquet(CLEAN_DIR / f"{name}.parquet")
        pd.testing.assert_frame_equal(table, saved, check_dtype=False)


def test_cleaning_gives_the_saved_log(result):
    saved = pd.read_csv(REPORTS_DIR / "cleaning_log.csv")
    pd.testing.assert_frame_equal(result.log.step_table(), saved, check_dtype=False)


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
