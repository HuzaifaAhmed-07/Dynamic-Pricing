"""Price elasticity: how many percent demand changes when the price changes by 1%.

One Poisson regression per category, on training weeks only. Product effects mean that a product is
only compared with itself, and the controls remove what else moved demand in that week.
"""

import warnings

import numpy as np
import pandas as pd
import statsmodels.api as sm
from joblib import Parallel, cpu_count, delayed
from scipy import stats

from pricing.features.features import WEEK
from pricing.models.forecast import PRICE_FEATURES, fit, predict_rate


def elasticity_table(table: pd.DataFrame, config: dict, excluded: list[str]) -> pd.DataFrame:
    """Usable training weeks with a known price of our own and of a competitor."""
    rows = table[~table["is_test"] & table["usable"] & ~table["category"].isin(excluded)].copy()
    rows["log_competitor"] = np.log(rows["price"] / rows["price_vs_median"])
    # Share of the week inside the days before and after Eid.
    ahead = rows["days_to_eid"].to_numpy()[:, None] - np.arange(WEEK)
    behind = rows["days_since_eid"].to_numpy()[:, None] + np.arange(WEEK)
    behind = np.where(ahead < 0, -ahead, behind)  # Eid falls inside this week
    rows["before_eid"] = ((ahead >= 1) & (ahead <= config["before_eid_days"])).mean(axis=1)
    rows["after_eid"] = ((behind >= 1) & (behind <= config["after_eid_days"])).mean(axis=1)
    needed = ["price_elasticity", "price_carry_forward", "log_competitor"]
    return rows.dropna(subset=needed).reset_index(drop=True)


def regress(rows: pd.DataFrame, slopes: pd.DataFrame, controls: list[str]):
    """Poisson regression with product effects, adjusted for the number of available days."""
    effects = pd.get_dummies(rows["sku"], prefix="sku", dtype=float)
    used = rows[controls].astype(float)
    used = used - used.mean()
    used = used.loc[:, used.abs().max() > 1e-9]
    x = pd.concat([slopes, used, effects], axis=1)
    offset = np.log(rows["available_days"] / WEEK)
    model = sm.GLM(rows["units"], x, family=sm.families.Poisson(), offset=offset)
    return model, model.fit(scale="X2")  # errors allow for more noise than pure Poisson


def fit_category(rows: pd.DataFrame, price: str, controls: list[str]) -> dict:
    """Slope of one category, with an error that allows weeks of one product to be alike.

    Clustered errors can be too small with only 5 to 12 products, so the larger of the clustered
    and the ordinary error is used, with a t distribution of (products - 1) degrees of freedom.
    """
    log_price = np.log(rows[price])
    slopes = pd.DataFrame({"log_price": log_price - log_price.mean()})
    model, plain = regress(rows, slopes, controls)
    groups = rows["sku"].astype("category").cat.codes.to_numpy()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # few clusters: only the price slope is read
        clustered = model.fit(cov_type="cluster", cov_kwds={"groups": groups})
    products = rows["sku"].nunique()
    return {
        "estimate": float(plain.params["log_price"]),
        "error": float(max(plain.bse["log_price"], clustered.bse["log_price"])),
        "freedom": products - 1,
        "products": products,
        "sku_weeks": len(rows),
    }


def shrink(estimate: np.ndarray, error: np.ndarray) -> tuple[np.ndarray, np.ndarray, float, float]:
    """Pull noisy estimates towards their mean: the noisier, the stronger.

    The real spread between groups is what is left of the observed spread after removing the
    noise (DerSimonian-Laird). Returns new estimates, new errors, the mean and that spread.
    """
    estimate, variance = np.asarray(estimate, float), np.asarray(error, float) ** 2
    weight = 1 / variance
    mean = (weight * estimate).sum() / weight.sum()
    excess = (weight * (estimate - mean) ** 2).sum() - (len(estimate) - 1)
    spread = max(0.0, excess / (weight.sum() - (weight**2).sum() / weight.sum()))
    weight = 1 / (variance + spread)
    mean = (weight * estimate).sum() / weight.sum()
    trust = spread / (spread + variance)  # 1 = keep the estimate, 0 = use the mean
    new_variance = trust * variance + (1 - trust) ** 2 / weight.sum()
    return (
        trust * estimate + (1 - trust) * mean,
        np.sqrt(new_variance),
        float(mean),
        float(np.sqrt(spread)),
    )


def add_interval(table: pd.DataFrame, confidence: float) -> pd.DataFrame:
    wide = stats.t.ppf((1 + confidence) / 2, table["freedom"]) * table["error"]
    return table.assign(low=table["estimate"] - wide, high=table["estimate"] + wide)


def category_estimates(rows: pd.DataFrame, config: dict) -> pd.DataFrame:
    """Every regression version, before (`raw`) and after pulling towards the overall mean."""
    parts = []
    for version, choice in config["versions"].items():
        controls = config["controls"] if choice["controls"] else []
        table = pd.DataFrame(
            {"version": version, "category": category,
             **fit_category(part.reset_index(drop=True), choice["price"], controls)}
            for category, part in rows.groupby("category")
        )  # fmt: skip
        table["raw"], table["raw_error"] = table["estimate"], table["error"]
        table["estimate"], table["error"], table["overall_mean"], table["spread"] = shrink(
            table["raw"], table["raw_error"]
        )
        parts.append(add_interval(table, config["confidence"]))
    return pd.concat(parts, ignore_index=True)


def count_price_changes(daily: pd.DataFrame, last_day: pd.Timestamp) -> pd.Series:
    """How often the listed price differed from the one seen at the sale before, per product."""
    seen = daily[daily["price_seen"] & daily["price"].notna() & (daily["date"] <= last_day)]
    seen = seen.sort_values(["sku", "date"])
    before = seen.groupby("sku")["price"].shift()
    changed = before.notna() & seen["price"].ne(before)
    return changed.groupby(seen["sku"]).sum()


def sku_estimates(
    rows: pd.DataFrame, categories: pd.DataFrame, changes: pd.Series, config: dict
) -> pd.DataFrame:
    """One slope per product for the main version, pulled towards its category's slope."""
    price = config["versions"][config["main_version"]]["price"]
    main = categories[categories["version"] == config["main_version"]].set_index("category")
    parts = []
    for category, part in rows.groupby("category"):
        part = part.reset_index(drop=True)
        own = pd.get_dummies(part["sku"], prefix="slope", dtype=float)
        logs = np.log(part[price])
        logs = logs - logs.groupby(part["sku"]).transform("mean")
        slopes = own.mul(logs, axis=0)
        _, result = regress(part, slopes, config["controls"])
        raw, error = result.params[slopes.columns], result.bse[slopes.columns]
        centre, centre_error = main.loc[category, "estimate"], main.loc[category, "error"]
        _, _, _, spread = shrink(raw.to_numpy(), error.to_numpy())
        trust = spread**2 / (spread**2 + error.to_numpy() ** 2)
        table = pd.DataFrame(
            {
                "sku": [name.removeprefix("slope_") for name in slopes.columns],
                "category": category,
                "raw": raw.to_numpy(),
                "raw_error": error.to_numpy(),
                "estimate": trust * raw.to_numpy() + (1 - trust) * centre,
                "error": np.sqrt(trust * error.to_numpy() ** 2 + ((1 - trust) * centre_error) ** 2),
                "freedom": main.loc[category, "freedom"],
            }
        )
        table["price_changes"] = table["sku"].map(changes)
        parts.append(add_interval(table, config["confidence"]))
    return pd.concat(parts, ignore_index=True)


def forest_slopes(model, rows: pd.DataFrame, categories: list[str], step: float) -> pd.Series:
    """Elasticity the forest implies: its forecasts at a higher and at a lower price."""
    total = {}
    for change in (1 + step, 1 - step):
        moved = rows.copy()
        moved[PRICE_FEATURES] = moved[PRICE_FEATURES] * change
        rate = pd.Series(predict_rate("forest", model, moved, categories), index=rows.index)
        total[change] = np.log(rate.groupby(rows["category"]).sum())
    return (total[1 + step] - total[1 - step]) / np.log((1 + step) / (1 - step))


def resample_products(table: pd.DataFrame, rng: np.random.Generator) -> pd.DataFrame:
    """Draw as many products per category as there are, with replacement, with all their weeks."""
    rows_of = table.groupby("sku").indices
    drawn = []
    for _, skus in table.groupby("category")["sku"].unique().items():
        drawn += [rows_of[sku] for sku in rng.choice(np.asarray(skus), len(skus))]
    return table.iloc[np.concatenate(drawn)]


def forest_estimates(
    model, table: pd.DataFrame, setting: dict, categories: list[str], excluded: list[str],
    config: dict, seed: int,
) -> pd.DataFrame:  # fmt: skip
    """The forest's slope per category, with an interval from refits on resampled products."""
    train = table[~table["is_test"] & table["usable"]].reset_index(drop=True)
    rows = train[~train["category"].isin(excluded)]
    rng = np.random.default_rng(seed)
    small = {**setting, "n_estimators": config["forest_refit_trees"]}
    samples = [resample_products(train, rng) for _ in range(config["forest_refits"])]

    def refit_slopes(number: int) -> pd.Series:
        refit = fit("forest", samples[number], small, categories, seed + number + 1, threads=1)
        return forest_slopes(refit, rows, categories, config["forest_price_step"])

    workers = max(1, (cpu_count() or 1) - 2)  # leave the computer usable
    refits = Parallel(n_jobs=workers, prefer="threads")(
        delayed(refit_slopes)(number) for number in range(len(samples))
    )
    draws = pd.concat(refits, axis=1)
    tail = (1 - config["confidence"]) / 2
    slopes = forest_slopes(model, rows, categories, config["forest_price_step"])
    return pd.DataFrame(
        {
            "version": "forest",
            "category": slopes.index,
            "estimate": slopes.to_numpy(),
            "error": draws.std(axis=1).reindex(slopes.index).to_numpy(),
            "low": draws.quantile(tail, axis=1).reindex(slopes.index).to_numpy(),
            "high": draws.quantile(1 - tail, axis=1).reindex(slopes.index).to_numpy(),
            "products": rows.groupby("category")["sku"].nunique().reindex(slopes.index).to_numpy(),
            "sku_weeks": rows.groupby("category").size().reindex(slopes.index).to_numpy(),
        }
    )
