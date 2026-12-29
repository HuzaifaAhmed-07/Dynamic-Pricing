"""Metrics, folds and forecast models on a small made-up table."""

import joblib
import numpy as np
import pandas as pd
import pytest

from pricing.config import load_config
from pricing.features.features import FEATURES, KEYS, OUTCOMES
from pricing.models import forecast as fc
from pricing.models.metrics import bias, score_groups, wape
from pricing.models.run import add_bands

CATEGORIES = ["mice", "ram"]
CONFIG = {
    "folds": 4,
    "fold_weeks": 5,
    "forest": {"fixed": {"n_estimators": 10}, "tried": [{"min_samples_leaf": 5}]},
    "boosting": {"fixed": {"max_iter": 20}, "tried": [{"max_leaf_nodes": 7}]},
}


@pytest.fixture(scope="module")
def table() -> pd.DataFrame:
    rng = np.random.default_rng(0)
    weeks = pd.date_range("2025-01-07", periods=45, freq="7D")
    grid = pd.MultiIndex.from_product([weeks, list("abcdef")], names=["week_start", "sku"])
    out = grid.to_frame(index=False)
    for name in [*KEYS, *OUTCOMES, *FEATURES]:
        if name not in out:
            out[name] = rng.random(len(out))
    out["category"] = np.where(out["sku"] < "d", "mice", "ram")
    out["price"] = rng.uniform(800, 1200, len(out))
    out["available_days"] = rng.integers(3, 8, len(out))
    out["usable"] = out["available_days"] >= 4
    out["is_test"] = out["week_start"] >= weeks[-9]
    # Dearer products sell MORE here, so a model without the price rule would learn the wrong sign.
    out["units"] = rng.poisson(out["price"] / 200 * out["available_days"] / 7).astype(float)
    return out


def test_metrics_by_hand():
    actual, forecast = pd.Series([2.0, 0.0, 8.0]), pd.Series([3.0, 1.0, 5.0])
    assert wape(actual, forecast) == pytest.approx(5 / 10)
    assert bias(actual, forecast) == pytest.approx(-0.1)


def test_an_empty_forecast_is_an_error():
    with pytest.raises(ValueError, match="empty"):
        wape(pd.Series([1.0, 2.0]), pd.Series([1.0, np.nan]))


def test_scores_are_made_per_group():
    table = pd.DataFrame({"g": ["x", "x", "y"], "units": [1.0, 3.0, 4.0], "m": [2.0, 3.0, 2.0]})
    scores = score_groups(table, ["g"], ["m"]).set_index("g")
    assert scores["wape"].to_dict() == {"x": 0.25, "y": 0.5}


def test_folds_come_in_order_and_stop_before_the_final_weeks(table):
    folds = fc.make_folds(table, CONFIG)
    assert len(folds) == 4
    assert all(a[1] < b[0] for a, b in zip(folds, folds[1:], strict=False))
    final = table.loc[table["is_test"], "week_start"].min()
    assert folds[-1][1] == final - pd.Timedelta(days=7)


def test_real_folds_are_36_weeks_before_the_final_nine():
    config = load_config("models")
    weeks = pd.date_range("2024-12-03", periods=104, freq="7D")
    table = pd.DataFrame({"week_start": weeks, "is_test": weeks >= pd.Timestamp("2026-09-29")})
    folds = fc.make_folds(table, config)
    assert folds[0][0] == pd.Timestamp("2026-01-20")
    assert folds[-1][1] == pd.Timestamp("2026-09-22")


def test_a_fold_never_learns_from_itself_or_from_later_weeks(table):
    """Other outcomes in the last fold and in the final weeks change no forecast."""
    before, _, _ = fc.validate(table, CONFIG, CATEGORIES, seed=1)
    later = table.copy()
    start = fc.make_folds(table, CONFIG)[-1][0]
    later.loc[later["week_start"] >= start, "units"] = 999.0
    after, _, _ = fc.validate(later, CONFIG, CATEGORIES, seed=1)
    pd.testing.assert_frame_equal(before[fc.MODELS], after[fc.MODELS])


def test_only_listed_features_are_used(table):
    for one_hot in (True, False):
        used = set(fc.design(table, CATEGORIES, one_hot))
        assert not used & {*OUTCOMES, *KEYS}
    with pytest.raises(ValueError, match="unknown"):
        fc.design(table, ["mice"], one_hot=True)


def test_boosting_never_forecasts_more_at_a_higher_price(table):
    model = fc.fit("boosting", table, {"max_iter": 40}, CATEGORIES, 1)
    previous = np.full(len(table), np.inf)
    for change in np.linspace(0.7, 1.3, 13):
        moved = table.copy()
        moved[fc.PRICE_FEATURES] *= change
        rate = fc.predict_rate("boosting", model, moved, CATEGORIES)
        assert (rate <= previous + 1e-9).all()
        previous = rate


def test_forecast_is_adjusted_for_available_days():
    table = pd.DataFrame({"available_days": [7, 4]})
    assert fc.to_units([7.0, 7.0], table).tolist() == [7.0, 4.0]


def test_baselines_fall_back_to_the_longer_average():
    table = pd.DataFrame(
        {"units_lag_1w": [1.0, np.nan, np.nan], "units_mean_4w": [2.0, 2.0, np.nan],
         "units_mean_13w": [3.0, 3.0, 3.0]}
    )  # fmt: skip
    assert fc.baseline_rate("last_week", table).tolist() == [1, 2, 3]
    assert fc.baseline_rate("average_4w", table).tolist() == [2, 2, 3]


def test_volume_bands():
    table = pd.DataFrame({"units_mean_13w": [0.0, 1.0, 2.9, 3.0, np.nan]})
    bands = load_config("models")["volume_bands"]
    assert add_bands(table, bands)["volume"].tolist() == [
        "slow", "medium", "medium", "fast", "unknown",
    ]  # fmt: skip


@pytest.mark.parametrize("kind", fc.LEARNERS)
def test_a_saved_model_gives_the_same_forecast(kind, table, tmp_path):
    model = fc.fit(kind, table, fc.settings_of(CONFIG, kind)[0], CATEGORIES, 1)
    joblib.dump(model, tmp_path / "model.joblib")
    again = joblib.load(tmp_path / "model.joblib")
    # Threads add up the trees in any order, which changes the 16th digit.
    np.testing.assert_allclose(
        fc.predict_rate(kind, model, table, CATEGORIES),
        fc.predict_rate(kind, again, table, CATEGORIES),
        rtol=1e-12,
    )
