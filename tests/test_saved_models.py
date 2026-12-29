"""The saved models and reports come from this code and this data."""

import json

import numpy as np
import pandas as pd
import pytest

from pricing.config import load_config
from pricing.features.features import build_features
from pricing.models import elasticity as el
from pricing.models import forecast as fc
from pricing.paths import CLEAN_DIR, MODELS_DIR, REPORTS_DIR

CONFIG, SETTINGS = load_config("models"), load_config("settings")


@pytest.fixture(scope="module")
def table():
    return pd.read_parquet(CLEAN_DIR / "features.parquet")


@pytest.fixture(scope="module")
def saved():
    names = ("forecasts", "elasticity_category", "elasticity_sku")
    return {name: pd.read_parquet(MODELS_DIR / f"{name}.parquet") for name in names}


def test_features_come_from_this_code(table):
    names = ("sku_day", "competitor_prices", "items")
    daily, competitors, items = (pd.read_parquet(CLEAN_DIR / f"{n}.parquet") for n in names)
    again = build_features(
        daily, competitors, items, load_config("calendar"), load_config("features")
    )
    pd.testing.assert_frame_equal(again, table, check_dtype=False)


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


def test_reports_show_the_saved_scores(saved):
    """The scored reports hold the same forecasts and estimates as the saved models."""
    keys = ["period", "view", "group", "model"]
    metrics = json.loads((MODELS_DIR / "metrics.json").read_text("utf-8"))["forecast"]
    ours = pd.DataFrame(metrics).set_index(keys)[["wape", "bias"]]
    report = pd.read_csv(REPORTS_DIR / "forecast_scores.csv").set_index(keys)
    pd.testing.assert_frame_equal(ours, report[["wape", "bias"]], atol=1e-4, rtol=0)
    keys = ["version", "category"]
    ours = saved["elasticity_category"].set_index(keys)[["estimate", "low", "high"]]
    report = pd.read_csv(REPORTS_DIR / "elasticity_scores.csv").set_index(keys)
    pd.testing.assert_frame_equal(ours, report[["estimate", "low", "high"]], atol=1e-4, rtol=0)
