"""The Phase 4 gate on the frozen dataset. Skipped on a computer without the data and models."""

import json

import numpy as np
import pandas as pd
import pytest

from pricing.config import load_config
from pricing.evaluate.models import (
    GATE_ERROR,
    LIMIT,
    expected_units,
    load_true,
    score_all,
    unexpected_failures,
)
from pricing.features.features import is_available
from pricing.models import elasticity as el
from pricing.models import forecast as fc
from pricing.paths import CLEAN_DIR, MODELS_DIR
from pricing.simulate.truth import TRUTH_DIR

pytestmark = pytest.mark.skipif(
    not (MODELS_DIR / "forecasts.parquet").is_file() or not (TRUTH_DIR / "daily.parquet").is_file(),
    reason="no data or models on this computer; run `pricing.cli train`",
)
CONFIG, SETTINGS = load_config("models"), load_config("settings")


@pytest.fixture(scope="module")
def table():
    return pd.read_parquet(CLEAN_DIR / "features.parquet")


@pytest.fixture(scope="module")
def saved():
    names = ("forecasts", "elasticity_category", "elasticity_sku")
    return {name: pd.read_parquet(MODELS_DIR / f"{name}.parquet") for name in names}


@pytest.fixture(scope="module")
def scores(saved):
    return score_all(*saved.values())


def test_gate(scores):
    """Everything but the elasticity error, which has its own test below."""
    checks = scores["phase4_gate"].set_index("name")["passed"]
    assert len(checks) == 4
    assert (checks.drop("elasticity_error") == "PASS").all(), checks.to_string()


@pytest.mark.xfail(strict=True, reason=CONFIG["known_gate_failures"]["elasticity_error"]["reason"])
def test_gate_elasticity_error(scores):
    """Known failure. The limit is unchanged; `strict` reports it if this ever starts to pass."""
    checks = scores["phase4_gate"].set_index("name")["passed"]
    assert checks["elasticity_error"] == "PASS"


def test_the_recorded_failure_is_the_measured_one(scores):
    table = scores["elasticity_summary"].set_index("version")
    assert GATE_ERROR == 0.5
    assert table.loc["controlled_midpoint", "average_error"] == pytest.approx(0.547, abs=5e-4)
    assert table["note"].str.contains("calculated after the result").all()


def test_only_the_recorded_failure_is_accepted():
    known = CONFIG["known_gate_failures"]
    checks = pd.DataFrame({"name": ["elasticity_error", "x"], "result": ["0.547", "1"],
                           "passed": ["FAIL", "FAIL"]})  # fmt: skip
    assert unexpected_failures(checks, known) == ["x"]
    checks["result"] = ["0.900", "1"]
    assert unexpected_failures(checks, known) == ["elasticity_error", "x"]


def test_saved_forecasts_come_from_this_code(table, saved):
    """Train the folds again with the chosen settings only."""
    chosen = json.loads((MODELS_DIR / "metadata.json").read_text("utf-8"))["chosen_settings"]
    config = {**CONFIG, **{k: {"fixed": {}, "tried": [chosen[k]]} for k in fc.LEARNERS}}
    again, _, _ = fc.validate(table, config, SETTINGS["categories"], SETTINGS["seed"])
    before = saved["forecasts"].query("fold != 'final'").reset_index(drop=True)
    np.testing.assert_allclose(again[fc.MODELS], before[fc.MODELS], rtol=1e-6)


def test_saved_elasticities_come_from_this_code(table, saved):
    rules = CONFIG["elasticity"]
    rows = el.elasticity_table(table, rules, list(SETTINGS["excluded_categories"]))
    assert not rows["is_test"].any()
    assert "ram" not in set(rows["category"])
    again = el.category_estimates(rows, rules)
    before = saved["elasticity_category"].query("version != 'forest'").reset_index(drop=True)
    np.testing.assert_allclose(again["estimate"], before["estimate"], rtol=1e-4)


def test_seven_categories_in_four_versions(saved):
    counts = saved["elasticity_category"].groupby("version")["category"].nunique()
    assert counts.to_dict() == dict.fromkeys([*CONFIG["elasticity"]["versions"], "forest"], 7)


def test_final_weeks_are_scored_only_when_opened(saved):
    assert ("final" in set(saved["forecasts"]["fold"])) == CONFIG["final_test_opened"]


def test_noise_limit_counts_only_available_days(saved):
    """Recount a few SKU-weeks by hand."""
    daily = pd.read_parquet(CLEAN_DIR / "sku_day.parquet")
    _, true = load_true()
    weeks = saved["forecasts"].query("available_days < 7").head(5)
    found = expected_units(daily, true, weeks)
    good = daily.loc[is_available(daily), ["date", "sku"]].merge(true, on=["date", "sku"])
    for index, week in weeks.iterrows():
        last = week["week_start"] + pd.Timedelta(days=6)
        part = good[good["sku"].eq(week["sku"]) & good["date"].between(week["week_start"], last)]
        assert len(part) == week["available_days"]
        total = (part["expected_counter"] + part["expected_online"]).sum()
        assert found[index] == pytest.approx(total)


def test_noise_limit_is_beside_every_score(scores):
    table = scores["forecast_scores"]
    assert LIMIT not in set(table["model"])
    assert table["noise_limit_wape"].notna().all()
