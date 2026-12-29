"""Train the models and save models, metadata and metrics together in `models/`."""

import json
from pathlib import Path

import joblib
import pandas as pd
import sklearn

from pricing.config import load_config
from pricing.features.features import FEATURES, WEEK
from pricing.models import elasticity as el
from pricing.models import forecast as fc
from pricing.models.metrics import score_groups
from pricing.paths import CLEAN_DIR, MODELS_DIR


def add_bands(forecasts: pd.DataFrame, bands: dict) -> pd.DataFrame:
    """Sales volume of the product, measured before the forecast."""
    edges = [low for low, _ in bands.values()] + [float("inf")]
    volume = pd.cut(forecasts["units_mean_13w"], edges, labels=list(bands), right=False)
    return forecasts.assign(volume=volume.astype(object).fillna("unknown"))


def score_forecasts(forecasts: pd.DataFrame, models: list[str]) -> pd.DataFrame:
    """Scores per fold, and per category and sales volume over the folds and the final weeks."""
    table = forecasts.assign(
        period=forecasts["fold"].map(lambda f: "final 9 weeks" if f == "final" else "validation")
    )
    views = {"fold": "fold", "category": "category", "volume": "volume", "all": None}
    parts = []
    for view, column in views.items():
        rows = table.assign(group=table[column] if column else "all", view=view)
        if view == "fold":
            rows = rows[rows["period"] == "validation"]
        parts.append(score_groups(rows, ["period", "view", "group"], models))
    return pd.concat(parts, ignore_index=True)


def train_all(table: pd.DataFrame, daily: pd.DataFrame, config: dict, settings: dict) -> dict:
    """Validate, choose settings, train the final models and estimate elasticities."""
    categories, seed = settings["categories"], settings["seed"]
    excluded = list(settings["excluded_categories"])
    forecasts, chosen, tuning = fc.validate(table, config, categories, seed)
    train = table[~table["is_test"]]
    models = {
        kind: fc.fit(kind, train, setting, categories, seed) for kind, setting in chosen.items()
    }
    if config["final_test_opened"]:
        final = fc.forecast_test(table, models, categories, list(forecasts.columns))
        forecasts = pd.concat([forecasts, final], ignore_index=True)

    rules = config["elasticity"]
    rows = el.elasticity_table(table, rules, excluded)
    by_category = el.category_estimates(rows, rules)
    last_day = train["week_start"].max() + pd.Timedelta(days=WEEK - 1)
    changes = el.count_price_changes(daily, last_day)
    by_sku = el.sku_estimates(rows, by_category, changes, rules)
    forest = el.forest_estimates(
        models["forest"], table, chosen["forest"], categories, excluded, rules, seed
    )
    possible = ~table["is_test"] & table["usable"] & ~table["category"].isin(excluded)
    return {
        "models": models,
        "forecasts": add_bands(forecasts, config["volume_bands"]),
        "chosen": chosen,
        "tuning": tuning,
        "categories": pd.concat([by_category, forest], ignore_index=True),
        "skus": by_sku,
        "elasticity_rows": {"used": len(rows), "no_known_price": int(possible.sum()) - len(rows)},
    }


def save(result: dict, table: pd.DataFrame, config: dict, settings: dict, folder: Path) -> None:
    """Everything a later phase needs, in one folder."""
    folder.mkdir(parents=True, exist_ok=True)
    for kind, model in result["models"].items():
        joblib.dump(model, folder / f"forecast_{kind}.joblib", compress=3)
    result["forecasts"].to_parquet(folder / "forecasts.parquet", index=False)
    result["categories"].to_parquet(folder / "elasticity_category.parquet", index=False)
    result["skus"].to_parquet(folder / "elasticity_sku.parquet", index=False)
    train = table[~table["is_test"] & table["usable"]]
    metadata = {
        "features": list(FEATURES),
        "categories": settings["categories"],
        "excluded_from_elasticity": settings["excluded_categories"],
        "seed": settings["seed"],
        "chosen_settings": result["chosen"],
        "trained_on": {
            "first_week": str(train["week_start"].min().date()),
            "last_week": str(train["week_start"].max().date()),
            "sku_weeks": len(train),
        },
        "elasticity_sku_weeks": result["elasticity_rows"],
        "main_elasticity": config["elasticity"]["main_version"],
        "final_test_opened": config["final_test_opened"],
        "scikit_learn": sklearn.__version__,
    }
    metrics = {
        "forecast": score_forecasts(result["forecasts"], fc.MODELS).to_dict("records"),
        "tuning": json.loads(result["tuning"].to_json(orient="records")),
    }
    for name, content in (("metadata", metadata), ("metrics", metrics)):
        (folder / f"{name}.json").write_text(json.dumps(content, indent=2), encoding="utf-8")


def run() -> None:
    """Entry point of `pricing.cli train`."""
    config, settings = load_config("models"), load_config("settings")
    table = pd.read_parquet(CLEAN_DIR / "features.parquet")
    daily = pd.read_parquet(CLEAN_DIR / "sku_day.parquet")
    result = train_all(table, daily, config, settings)
    save(result, table, config, settings, MODELS_DIR)
    print("Chosen settings:")
    for kind, setting in result["chosen"].items():
        print(f"  {kind}: {setting}")
    print(f"Elasticity SKU-weeks: {result['elasticity_rows']}")
    scores = score_forecasts(result["forecasts"], fc.MODELS)
    scores = scores[scores["view"].isin(["fold", "all"])]
    wide = scores.pivot_table(index=["period", "group"], columns="model", values="wape")
    print(f"\nWeekly forecast error (WAPE):\n{wide[fc.MODELS].round(3).to_string()}")
    print(f"Saved in {MODELS_DIR.name}/.")
