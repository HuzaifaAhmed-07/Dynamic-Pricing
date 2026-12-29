"""Forecast of next week's units: two simple baselines, Random Forest and gradient boosting.

Models learn units per available day (x 7), so a week with two closed days does not look like a
week of low demand. The forecast is then multiplied by the available days of the week.
"""

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor, RandomForestRegressor

from pricing.features.features import FEATURES, WEEK
from pricing.models.metrics import wape

BASELINES = {"last_week": "units_lag_1w", "average_4w": "units_mean_4w"}
LEARNERS = ("forest", "boosting")
MODELS = [*BASELINES, *LEARNERS]
# All of them move with our price, so all of them must push the forecast the same way.
PRICE_FEATURES = ["price", "price_vs_normal", "price_vs_cheapest", "price_vs_median"]


def make_folds(table: pd.DataFrame, config: dict) -> list[tuple[pd.Timestamp, pd.Timestamp]]:
    """First and last week of each validation block. Each block trains on all weeks before it."""
    weeks = np.sort(table.loc[~table["is_test"], "week_start"].unique())
    size = config["fold_weeks"]
    blocks = [weeks[len(weeks) - size * k :][:size] for k in range(config["folds"], 0, -1)]
    return [(pd.Timestamp(block[0]), pd.Timestamp(block[-1])) for block in blocks]


def design(table: pd.DataFrame, categories: list[str], one_hot: bool) -> pd.DataFrame:
    """Feature matrix. Only columns named in FEATURES are ever used."""
    x = table[list(FEATURES)].copy()
    category = x.pop("category")
    if not category.isin(categories).all():
        raise ValueError("unknown product category")
    x = x.astype(float)
    if one_hot:
        for name in categories:
            x[f"is_{name}"] = category.eq(name).astype(float)
    else:
        x["category"] = category.map({name: i for i, name in enumerate(categories)}).astype(float)
    return x


def fit(
    kind: str, table: pd.DataFrame, setting: dict, categories: list[str], seed: int,
    threads: int = -1,
):  # fmt: skip
    """Train one model on usable weeks. Weeks with more available days weigh more."""
    rows = table[table["usable"]]
    x = design(rows, categories, one_hot=kind == "forest")
    rate = rows["units"] / rows["available_days"] * WEEK
    if kind == "forest":
        model = RandomForestRegressor(**setting, random_state=seed, n_jobs=threads)
    else:
        model = HistGradientBoostingRegressor(
            loss="poisson",
            monotonic_cst={name: -1 for name in PRICE_FEATURES},
            categorical_features=["category"],
            early_stopping=False,
            random_state=seed,
            **setting,
        )
    return model.fit(x, rate, sample_weight=rows["available_days"])


def predict_rate(kind: str, model, table: pd.DataFrame, categories: list[str]) -> np.ndarray:
    """Expected units for a week with 7 available days."""
    return model.predict(design(table, categories, one_hot=kind == "forest"))


def baseline_rate(name: str, table: pd.DataFrame) -> pd.Series:
    """A baseline that has no value yet uses the longer average, so all models face equal rows."""
    rate = table[BASELINES[name]]
    return rate.fillna(table["units_mean_4w"]).fillna(table["units_mean_13w"])


def to_units(rate, table: pd.DataFrame) -> np.ndarray:
    """From units per 7 available days to units in the days that were available."""
    return np.asarray(rate) * table["available_days"].to_numpy() / WEEK


def settings_of(config: dict, kind: str) -> list[dict]:
    return [{**config[kind]["fixed"], **tried} for tried in config[kind]["tried"]]


def validate(table: pd.DataFrame, config: dict, categories: list[str], seed: int):
    """Forecast every fold with every setting.

    Returns the forecasts of the winning settings, the settings, and the score of every setting.
    """
    parts, tuning = [], []
    for number, (first, last) in enumerate(make_folds(table, config), start=1):
        train = table[table["week_start"] < first]
        block = table[table["week_start"].between(first, last) & table["usable"]].copy()
        block["fold"] = str(number)
        for name in BASELINES:
            block[name] = to_units(baseline_rate(name, block), block)
        for kind in LEARNERS:
            for i, setting in enumerate(settings_of(config, kind)):
                model = fit(kind, train, setting, categories, seed)
                units = to_units(predict_rate(kind, model, block, categories), block)
                block[f"{kind}_{i}"] = units
                tuning.append(
                    {"model": kind, "setting": i, **config[kind]["tried"][i],
                     "fold": number, "wape": wape(block["units"], units)}
                )  # fmt: skip
        parts.append(block)
    forecasts, scores = pd.concat(parts, ignore_index=True), pd.DataFrame(tuning)
    mean = scores.groupby(["model", "setting"])["wape"].mean()
    chosen = {}
    for kind in LEARNERS:
        best = int(mean[kind].idxmin())
        chosen[kind] = settings_of(config, kind)[best]
        forecasts[kind] = forecasts[f"{kind}_{best}"]
    keep = ["sku", "category", "week_start", "fold", "units", "available_days", "units_mean_13w"]
    return forecasts[[*keep, *MODELS]], chosen, scores


def forecast_test(
    table: pd.DataFrame, models: dict, categories: list[str], columns: list[str]
) -> pd.DataFrame:
    """Forecast the final weeks with models trained before them."""
    block = table[table["is_test"] & table["usable"]].copy()
    block["fold"] = "final"
    for name in BASELINES:
        block[name] = to_units(baseline_rate(name, block), block)
    for kind, model in models.items():
        block[kind] = to_units(predict_rate(kind, model, block, categories), block)
    return block[columns].reset_index(drop=True)
