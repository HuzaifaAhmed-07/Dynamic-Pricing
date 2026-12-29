"""Error measures for weekly forecasts."""

import numpy as np
import pandas as pd


def wape(actual: pd.Series, forecast: pd.Series) -> float:
    """Total absolute error divided by total units. MAPE would fail on weeks without sales."""
    if forecast.isna().any() if isinstance(forecast, pd.Series) else np.isnan(forecast).any():
        raise ValueError("a forecast is empty")  # a sum would skip it silently
    return float(np.abs(actual - forecast).sum() / actual.sum())


def bias(actual: pd.Series, forecast: pd.Series) -> float:
    """Total forecast compared with total units: +0.05 means 5% too high."""
    return float(forecast.sum() / actual.sum() - 1)


def score_groups(table: pd.DataFrame, by: list[str], models: list[str]) -> pd.DataFrame:
    """WAPE and bias of every model column, for each group of rows."""
    rows = []
    for key, part in table.groupby(by, sort=False, observed=True):
        for model in models:
            rows.append(
                {
                    **dict(zip(by, key, strict=True)),
                    "model": model,
                    "sku_weeks": len(part),
                    "units": float(part["units"].sum()),
                    "wape": wape(part["units"], part[model]),
                    "bias": bias(part["units"], part[model]),
                }
            )
    return pd.DataFrame(rows)
