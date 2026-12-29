"""Score forecasts and elasticities against the answer key.

The noise limit is the error of a forecaster who knows the true mean demand of every day. What is
left is luck. It is a yardstick, not a strict minimum: absolute error is lowest at the median, not
the mean, so for slow sellers a forecast below the mean could score slightly better.
"""

import pandas as pd

from pricing.config import load_config
from pricing.features.features import is_available, known_competitors
from pricing.models.forecast import LEARNERS, MODELS
from pricing.models.run import score_forecasts
from pricing.paths import CLEAN_DIR, MODELS_DIR, REPORTS_DIR
from pricing.simulate.truth import TRUTH_DIR

GATE_ERROR = 0.5
LIMIT = "noise_limit"


def expected_units(daily: pd.DataFrame, true_daily: pd.DataFrame, weeks: pd.DataFrame) -> pd.Series:
    """True expected units on the available days of every SKU-week in `weeks`."""
    days = daily.assign(good=is_available(daily))[["date", "sku", "good"]]
    days = days.merge(true_daily, on=["date", "sku"], validate="1:1")
    days = days[days["good"]]
    first = weeks["week_start"].min()
    number = (days["date"] - first).dt.days // 7
    days = days.assign(
        week_start=first + number * pd.Timedelta(days=7),
        expected=days["expected_counter"] + days["expected_online"],
    )
    total = days.groupby(["week_start", "sku"], as_index=False)["expected"].sum()
    joined = weeks[["week_start", "sku"]].merge(total, how="left", validate="m:1")
    return joined["expected"].set_axis(weeks.index)


def forecast_scores(forecasts: pd.DataFrame) -> pd.DataFrame:
    """One line per group and model, with the noise limit of the same rows beside it."""
    scores = score_forecasts(forecasts, [*MODELS, LIMIT])
    keys = ["period", "view", "group"]
    limit = scores[scores["model"] == LIMIT].set_index(keys)["wape"].rename("noise_limit_wape")
    return scores[scores["model"] != LIMIT].join(limit, on=keys)


def true_category_elasticity(
    products: pd.DataFrame, true_daily: pd.DataFrame, competitors: pd.DataFrame,
    simulator: dict, last_day: pd.Timestamp,
) -> pd.DataFrame:  # fmt: skip
    """`true` is the average of the products' true elasticities and is what the gate uses.

    `true_with_extra_drop` adds the channel mix and the extra fall in demand when we are much
    dearer than the cheapest competitor. It is only reported.
    """
    demand = simulator["demand"]
    days = true_daily[true_daily["date"] <= last_day]
    index = pd.DatetimeIndex(days["date"].unique()).sort_values()
    cheapest, _, _ = known_competitors(competitors, index, max_age=len(index))
    cheapest = cheapest.rename_axis("date").stack().rename("cheapest").reset_index()
    days = days.merge(cheapest, on=["date", "sku"], how="left")
    days = days.merge(products[["sku", "category", "elasticity"]], on="sku")
    factor = demand["channel_elasticity_factor"]
    units = days["expected_counter"] + days["expected_online"]
    slope = days["elasticity"] * (
        days["expected_counter"] * factor["counter"] + days["expected_online"] * factor["online"]
    )  # already multiplied by units
    dear = days["price"] > demand["dear_gap"] * days["cheapest"]
    slope = slope + units * dear * demand["dear_extra_elasticity"]
    totals = pd.DataFrame({"category": days["category"], "slope": slope, "units": units})
    totals = totals.groupby("category").sum()
    return pd.DataFrame(
        {
            "true": products.groupby("category")["elasticity"].mean(),
            "true_with_extra_drop": totals["slope"] / totals["units"],
        }
    )


def elasticity_scores(estimates: pd.DataFrame, true: pd.DataFrame) -> pd.DataFrame:
    table = estimates.join(true, on="category")
    table["error_abs"] = (table["estimate"] - table["true"]).abs()
    table["raw_error_abs"] = (table["raw"] - table["true"]).abs()
    table["interval_holds_true"] = table["true"].between(table["low"], table["high"])
    return table


def sku_scores(estimates: pd.DataFrame, products: pd.DataFrame) -> pd.DataFrame:
    table = estimates.merge(
        products[["sku", "elasticity"]].rename(columns={"elasticity": "true"}), on="sku"
    )
    table["error_abs"] = (table["estimate"] - table["true"]).abs()
    table["interval_holds_true"] = table["true"].between(table["low"], table["high"])
    return table


def gate(forecast: pd.DataFrame, elasticity: pd.DataFrame, main: str, folds: int) -> pd.DataFrame:
    """The three conditions of Phase 4, with the numbers behind them."""
    by_fold = forecast[forecast["view"] == "fold"].pivot(
        index="group", columns="model", values="wape"
    )
    rows = []
    for kind in LEARNERS:
        wins = int((by_fold[kind] < by_fold["average_4w"]).sum())
        rows.append((f"{kind} beats the 4-week average", f"{wins} of {folds} folds", wins == folds))
    error = elasticity.loc[elasticity["version"] == main, "error_abs"].mean()
    complete = bool(
        elasticity[["estimate", "low", "high"]].notna().all().all() and len(by_fold) == folds
    )
    lines = [
        ("forecast_beats_average", "forecast: a model beats the 4-week average in every fold",
         "; ".join(f"{name}: {value}" for name, value, _ in rows), any(ok for *_, ok in rows)),
        ("noise_limit_shown", "noise limit shown beside every score", f"{len(forecast)} scores",
         bool(forecast["noise_limit_wape"].notna().all())),
        ("elasticity_error", f"average elasticity error of {main} at most {GATE_ERROR}",
         f"{error:.3f}", error <= GATE_ERROR),
        ("elasticity_intervals", "every elasticity has a 95% interval",
         f"{len(elasticity)} estimates", complete),
    ]  # fmt: skip
    table = pd.DataFrame(lines, columns=["name", "check", "result", "passed"])
    table["passed"] = table["passed"].map({True: "PASS", False: "FAIL"})
    return table


def elasticity_summary(scores: pd.DataFrame) -> pd.DataFrame:
    """Average error per version.

    The last error column was calculated after the result was known. It explains the failed gate and
    never replaces the gate's number.
    """
    counting_drop = (scores["estimate"] - scores["true_with_extra_drop"]).abs()
    table = scores.assign(
        too_steep_by=scores["true"] - scores["estimate"], counting_drop=counting_drop
    )
    table = table.groupby("version", sort=False).agg(
        average_error=("error_abs", "mean"),
        average_error_before_pulling=("raw_error_abs", "mean"),
        too_steep_by=("too_steep_by", "mean"),
        typical_standard_error=("raw_error", "mean"),
        intervals_holding_true=("interval_holds_true", "sum"),
        categories=("category", "size"),
        error_counting_competitor_drop=("counting_drop", "mean"),
    )
    table["note"] = "error_counting_competitor_drop: calculated after the result, explanation only"
    return table.reset_index()


def unexpected_failures(checks: pd.DataFrame, known: dict) -> list[str]:
    """Failed checks that the owner has not accepted."""
    failed = checks[checks["passed"] == "FAIL"].set_index("name")["result"]
    accepted = {name: f"{failure['value']:.3f}" for name, failure in known.items()}
    return [name for name, result in failed.items() if accepted.get(name) != result]


def load_true() -> tuple[pd.DataFrame, pd.DataFrame]:
    products = pd.read_csv(TRUTH_DIR / "products.csv", dtype={"sku": str})
    return products, pd.read_parquet(TRUTH_DIR / "daily.parquet")


def score_all(forecasts: pd.DataFrame, categories: pd.DataFrame, skus: pd.DataFrame) -> dict:
    """All Phase 4 scores, from the tables that `train` saved."""
    config = load_config("models")
    products, true_daily = load_true()
    daily = pd.read_parquet(CLEAN_DIR / "sku_day.parquet")
    competitors = pd.read_parquet(CLEAN_DIR / "competitor_prices.parquet")
    features = pd.read_parquet(CLEAN_DIR / "features.parquet", columns=["week_start", "is_test"])
    last_day = features.loc[~features["is_test"], "week_start"].max() + pd.Timedelta(days=6)

    forecasts = forecasts.assign(**{LIMIT: expected_units(daily, true_daily, forecasts)})
    forecast = forecast_scores(forecasts)
    true = true_category_elasticity(
        products, true_daily, competitors, load_config("simulator"), last_day
    )
    elasticity = elasticity_scores(categories, true)
    return {
        "forecast_scores": forecast,
        "elasticity_scores": elasticity,
        "elasticity_summary": elasticity_summary(elasticity),
        "elasticity_sku_scores": sku_scores(skus, products),
        "phase4_gate": gate(
            forecast, elasticity, config["elasticity"]["main_version"], config["folds"]
        ),
    }


def show(result: dict) -> None:
    """The two tables of this phase, and the gate."""
    scores = result["forecast_scores"]
    for period, part in scores[scores["view"].isin(["fold", "all"])].groupby("period", sort=False):
        wide = part.pivot(index="group", columns="model", values="wape")[MODELS]
        wide["noise_limit"] = part.groupby("group")["noise_limit_wape"].first()
        print(f"\nWeekly WAPE, {period}:\n{wide.round(3).to_string()}")
    table = result["elasticity_scores"]
    wide = table.pivot(index="category", columns="version", values="estimate")
    wide.insert(0, "true", table.groupby("category")["true"].first())
    print(f"\nElasticity:\n{wide.round(2).to_string()}")
    columns = ["version", "average_error", "error_counting_competitor_drop"]
    print("\nAverage error (last column calculated after the result, explanation only):")
    print(result["elasticity_summary"][columns].round(3).to_string(index=False))
    print(f"\n{result['phase4_gate'].to_string(index=False)}")


def run() -> int:
    """Part of `pricing.cli evaluate`. Fails if a gate fails."""
    if not (MODELS_DIR / "forecasts.parquet").is_file():
        print("\nNo saved models: run `pricing.cli train` to score forecasts and elasticities.")
        return 0
    names = ("forecasts", "elasticity_category", "elasticity_sku")
    result = score_all(*(pd.read_parquet(MODELS_DIR / f"{name}.parquet") for name in names))
    for name, table in result.items():
        table.to_csv(
            REPORTS_DIR / f"{name}.csv", index=False, float_format="%.4f", lineterminator="\n"
        )
    show(result)
    known = load_config("models")["known_gate_failures"]
    unexpected = unexpected_failures(result["phase4_gate"], known)
    failed = result["phase4_gate"].query("passed == 'FAIL'")["name"]
    for name in failed:
        if name in unexpected:
            print(f"\nUnexpected failure: {name}")
        else:
            print(f"\nKnown failure, accepted by the owner: {name}. {known[name]['reason']}")
    return int(bool(unexpected))
