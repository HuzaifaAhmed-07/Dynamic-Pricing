"""Recommend prices for the week after the last day of the data."""

import joblib
import pandas as pd

from pricing.config import load_config
from pricing.features.features import WEEK
from pricing.optimize.engine import recommend
from pricing.optimize.inputs import decision_inputs, next_week_features
from pricing.paths import CLEAN_DIR, MODELS_DIR, REPORTS_DIR

INPUTS_FILE = MODELS_DIR / "decision_inputs.parquet"  # read by pricing.service


def recommend_all(inputs: pd.DataFrame, rules: dict) -> pd.DataFrame:
    """The inputs with the recommendation beside them, percentages before rupees."""
    results = pd.DataFrame([recommend(item, rules) for item in inputs.to_dict("records")])
    for name in ("active_limits", "broken_now"):
        results[name] = results[name].map(";".join)
    return pd.concat([inputs.reset_index(drop=True), results], axis=1)


def run() -> None:
    """Entry point of `pricing.cli optimize`."""
    rules, settings = load_config("optimize"), load_config("settings")
    names = ("sku_day", "competitor_prices", "items", "features")
    daily, competitors, items, features = (
        pd.read_parquet(CLEAN_DIR / f"{name}.parquet") for name in names
    )
    rows = next_week_features(
        daily, competitors, items, load_config("calendar"), load_config("features")
    )
    estimates = pd.read_parquet(MODELS_DIR / "elasticity_category.parquet")
    main = estimates[estimates["version"] == load_config("models")["elasticity"]["main_version"]]
    train_end = features.loc[~features["is_test"], "week_start"].max() + pd.Timedelta(days=WEEK - 1)
    boosting = joblib.load(MODELS_DIR / "forecast_boosting.joblib")
    inputs = decision_inputs(rows, daily, boosting, main, settings, train_end)
    inputs.insert(1, "name", inputs["sku"].map(items.set_index("sku")["name"]))
    inputs.to_parquet(INPUTS_FILE, index=False)
    table = recommend_all(inputs, rules)
    table.to_csv(
        REPORTS_DIR / "recommendations.csv", index=False, float_format="%.4f", lineterminator="\n"
    )
    print(f"Week from {rows['week_start'].iloc[0].date()}, {len(table)} products")
    print(table["action"].value_counts().to_string())
    print("\nWhy HOLD:\n" + table["hold_reason"].value_counts().to_string())
