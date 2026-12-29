"""True profit of each pricing method, from the simulator's own demand formula.

Expected units are used, not drawn ones, so luck does not decide which method wins. Counter
bargaining, online discounts, cancelled, refused and returned orders are all included. Stock-outs
are ignored for every method.
"""

import hashlib
import json
from dataclasses import dataclass

import joblib
import numpy as np
import pandas as pd

from pricing.config import load_config
from pricing.features.features import WEEK
from pricing.models.forecast import PRICE_FEATURES, predict_rate
from pricing.optimize.engine import recommend, relative_gain
from pricing.optimize.inputs import decision_inputs, usual_markups
from pricing.optimize.limits import LIMITS, best_allowed, candidate_prices, limit_checks
from pricing.paths import CLEAN_DIR, CONFIG_DIR, MODELS_DIR, REPORTS_DIR, ROOT
from pricing.simulate.products import load_products
from pricing.simulate.truth import TRUTH_DIR
from pricing.simulate.world import CHANNELS, World, build_world, outcome_rates, price_effect

METHODS = {
    "keep": "Keep current price",
    "cost_plus": "Cost plus fixed markup",
    "forest_sweep": "Random Forest sweep",
    "engine": "Our engine",
    "engine_carry_forward": "Our engine, carry-forward (sensitivity only)",
    "perfect": "Perfect knowledge",
}


def make_world(seed: int, scenario: dict | None = None) -> World:
    """The true world of a seed, without running the shop."""
    settings, config = load_config("settings"), load_config("simulator")
    products = load_products(config, settings["seed"])
    return build_world(
        products, settings, config, load_config("calendar"), load_config("calibration"), seed,
        scenario,
    )  # fmt: skip


@dataclass(frozen=True)
class TrueDemand:
    """What really happens at any price."""

    world: World
    simulator: dict
    paid: dict[str, np.ndarray]  # paid price / listed price, per channel and day
    kept: dict[str, np.ndarray]  # share of orders kept and paid, per channel and day

    def week(self, sku: str, start: pd.Timestamp, prices) -> dict[str, np.ndarray]:
        """Expected units, revenue and profit of one week at each price, held all week."""
        world, rules = self.world, self.simulator["demand"]
        prices = np.asarray(prices, dtype=float)[:, None]
        i = int(np.flatnonzero(world.products["sku"].to_numpy() == sku)[0])
        first = world.days.get_loc(start)
        days = slice(first, first + WEEK)
        listed, cost = world.price[days, i], world.cost[days, i]
        market = world.reference[days, i]
        cheapest = np.nanmin(np.stack([c[days, i] for c in world.competitors.values()]), axis=0)

        def drop(price):  # demand falls faster when much dearer than the cheapest competitor
            too_dear = np.maximum(price / (rules["dear_gap"] * cheapest), 1)
            return too_dear ** rules["dear_extra_elasticity"]

        units = revenue = profit = 0.0
        for channel in CHANNELS:
            factor = rules["channel_elasticity_factor"][channel]
            slope = world.products["elasticity"].iloc[i] * factor
            effect = price_effect(prices / market, slope, world.scenario)
            effect = effect / price_effect(listed / market, slope, world.scenario)
            ordered = world.expected[channel][days, i] * effect
            ordered = ordered * drop(prices) / drop(listed)
            sold = ordered * self.kept[channel][days]
            paid = prices * self.paid[channel][days]
            units = units + ordered.sum(axis=1)
            revenue = revenue + (sold * paid).sum(axis=1)
            profit = profit + (sold * (paid - cost)).sum(axis=1)
        return {"units": units, "revenue": revenue, "profit": profit}


def true_demand(world: World) -> TrueDemand:
    simulator, calibration = load_config("simulator"), load_config("calibration")
    shop, sale = simulator["shop"], world.sale_day
    share = calibration["discounted_share"]["value"]
    depth = calibration["discount_depth"]["value"]
    online = np.where(
        sale, share["sale_days"] * depth["sale_days"], share["normal_days"] * depth["normal_days"]
    )
    bargain = shop["bargain_share"] * np.mean(shop["bargain_depth"])
    returned = simulator["order_outcome_rates"]["counter"]["returned"]
    return TrueDemand(
        world,
        simulator,
        paid={"counter": np.full(len(sale), 1 - bargain), "online": 1 - online},
        kept={
            "counter": np.full(len(sale), 1 - returned),
            "online": 1 - sum(outcome_rates(simulator, calibration, sale).values()),
        },
    )


def forest_units(forest, rows: pd.DataFrame, grids: list[np.ndarray], categories: list[str]):
    """The forest's forecast at every candidate price of every decision."""
    sizes = [len(grid) for grid in grids]
    moved = rows.iloc[np.repeat(np.arange(len(rows)), sizes)].reset_index(drop=True)
    change = np.concatenate(grids) / moved["price"].to_numpy()
    moved[PRICE_FEATURES] = moved[PRICE_FEATURES].mul(change, axis=0)
    rate = predict_rate("forest", forest, moved, categories)
    return np.split(rate, np.cumsum(sizes)[:-1])


def simple_choice(score: np.ndarray, base: float, grid, checks, minimum_gain: float | None):
    """Best allowed price of a method without evidence rules. No price means keep.

    `base` is the score of the current price. Without a minimum gain there is no gain rule.
    """
    chosen, active = best_allowed(score, checks, base)
    if chosen is None:
        return None, active, "no_allowed_price"
    if minimum_gain is not None and relative_gain(score[chosen], base) < minimum_gain:
        return None, active, "small_gain"
    return float(grid[chosen]), active, None


def compare_methods(
    rows: pd.DataFrame, inputs: pd.DataFrame, carry_forward: pd.DataFrame, markups: pd.Series,
    forest, truth: TrueDemand, rules: dict, categories: list[str],
) -> pd.DataFrame:  # fmt: skip
    """One line per decision and method, with its true weekly profit.

    `rows` are the feature rows of `inputs`; `carry_forward` differs only in its elasticities.
    """
    items = inputs.to_dict("records")
    other = carry_forward.to_dict("records")
    grids = [candidate_prices(i["price"], rules["search_width"], rules["rounding"]) for i in items]
    # The current price comes first, as the forest's own starting point.
    swept = forest_units(
        forest, rows, [np.r_[i["price"], g] for i, g in zip(items, grids, strict=True)], categories
    )
    lines = []
    for item, carried, grid, forecast in zip(items, other, grids, swept, strict=True):
        checks = limit_checks(grid, item, rules["limits"])
        true = truth.week(item["sku"], item["week_start"], np.r_[item["price"], grid])
        choices = {"keep": (None, [], None)}
        if item["excluded_reason"]:
            choices |= {name: (None, [], "excluded") for name in METHODS if name != "keep"}
        else:
            target = item["unit_cost"] * markups[item["category"]]
            choices["cost_plus"] = simple_choice(
                -np.abs(grid - target), -abs(item["price"] - target), grid, checks, None
            )
            swept_profit = (np.r_[item["price"], grid] - item["unit_cost"]) * forecast
            choices["forest_sweep"] = simple_choice(
                swept_profit[1:], swept_profit[0], grid, checks, rules["hold"]["minimum_gain"]
            )
            for name, version in (("engine", item), ("engine_carry_forward", carried)):
                found = recommend(version, rules)
                price = found["new_price"] if found["action"] == "CHANGE" else None
                choices[name] = (price, found["active_limits"], found["hold_reason"])
            choices["perfect"] = simple_choice(
                true["profit"][1:], true["profit"][0], grid, checks, 0
            )
        for method, (price, active, hold) in choices.items():
            at = 0 if price is None else 1 + int(np.flatnonzero(grid == price)[0])
            lines.append(
                {
                    "sku": item["sku"], "category": item["category"],
                    "week_start": item["week_start"], "method": method,
                    "current_price": item["price"], "price": price or item["price"],
                    "changed": price is not None and price != item["price"],
                    "hold_reason": hold or "", "active_limits": ";".join(active),
                    "limit_broken": price is not None
                    and not all(passed[at - 1] for passed in checks.values()),
                    "profit": true["profit"][at], "revenue": true["revenue"][at],
                    "units": true["units"][at], "profit_kept": true["profit"][0],
                }
            )  # fmt: skip
    return pd.DataFrame(lines)


def summarise(decisions: pd.DataFrame) -> pd.DataFrame:
    """One line per method. Percentages compare with keeping the current prices."""
    priced = decisions[~decisions["category"].isin(load_config("settings")["excluded_categories"])]
    total = decisions.groupby("method")[["profit", "revenue", "units"]].sum()
    kept, best = total.loc["keep"], total.loc["perfect", "profit"]
    lines = []
    for method in METHODS:
        part = priced[priced["method"] == method]
        changed = part[part["changed"]]
        row = total.loc[method]
        lines.append(
            {
                "method": method,
                "profit_gain": row["profit"] / kept["profit"] - 1,
                "share_of_possible_gain": (row["profit"] - kept["profit"])
                / (best - kept["profit"]),
                "revenue_change": row["revenue"] / kept["revenue"] - 1,
                "units_change": row["units"] / kept["units"] - 1,
                "decisions": len(part),
                "changed": part["changed"].mean(),
                "cut": (changed["price"] < changed["current_price"]).sum() / len(part),
                "changes_that_lose": (changed["profit"] < changed["profit_kept"] - 1e-6).mean(),
                "changed_prices_at_a_limit": changed["active_limits"].ne("").mean(),
                "limits_broken": int(part["limit_broken"].sum()),
                "profit": row["profit"],
                "revenue": row["revenue"],
            }
        )
    return pd.DataFrame(lines)


def score_shop(
    features: pd.DataFrame, daily: pd.DataFrame, models: dict, estimates: pd.DataFrame, world: World
) -> pd.DataFrame:
    """Every decision of the final weeks for one shop."""
    settings, rules = load_config("settings"), load_config("optimize")
    main = load_config("models")["elasticity"]["main_version"]
    rows = features[features["is_test"]].reset_index(drop=True)
    train_end = rows["week_start"].min() - pd.Timedelta(days=1)

    def inputs(version: str) -> pd.DataFrame:
        chosen = estimates[estimates["version"] == version]
        return decision_inputs(rows, daily, models["boosting"], chosen, settings, train_end)

    return compare_methods(
        rows, inputs(main), inputs(rules["sensitivity_version"]), usual_markups(features),
        models["forest"], true_demand(world), rules, settings["categories"],
    )  # fmt: skip


def score_frozen() -> pd.DataFrame:
    """The frozen dataset with the saved models."""
    models = {k: joblib.load(MODELS_DIR / f"forecast_{k}.joblib") for k in ("forest", "boosting")}
    return score_shop(
        pd.read_parquet(CLEAN_DIR / "features.parquet"),
        pd.read_parquet(CLEAN_DIR / "sku_day.parquet"),
        models,
        pd.read_parquet(MODELS_DIR / "elasticity_category.parquet"),
        make_world(load_config("settings")["seed"]),
    )


def seed_folder(seed: int, scenario: str = "A"):
    """Other shops live beside the answer key, because their folders hold their own answers."""
    parent = "seeds" if scenario == "A" else f"scenario_{scenario}"
    return TRUTH_DIR / parent / f"seed_{seed}"


def load_seeds(scenario: str = "A") -> dict[int, pd.DataFrame]:
    """Decisions of the seeds that were run with the present rules."""
    paths = {
        seed: seed_folder(seed, scenario) / "decisions.parquet"
        for seed in load_config("optimize")["seeds"]
    }
    found = {seed: pd.read_parquet(path) for seed, path in paths.items() if path.is_file()}
    return {seed: t.assign(seed=seed) for seed, t in found.items() if is_current(t)}


def rules_version() -> str:
    """Changes with the pricing rules, the engine's code or the model settings."""
    files = [CONFIG_DIR / "optimize.yaml", *sorted((ROOT / "src/pricing/optimize").glob("*.py"))]
    text = "".join(path.read_text("utf-8") for path in files)
    chosen = json.loads((MODELS_DIR / "metadata.json").read_text("utf-8"))["chosen_settings"]
    return hashlib.sha256((text + json.dumps(chosen, sort_keys=True)).encode()).hexdigest()[:12]


def is_current(decisions: pd.DataFrame) -> bool:
    return "rules" in decisions and (decisions["rules"] == rules_version()).all()


def across_seeds(by_seed: pd.DataFrame) -> pd.DataFrame:
    """Average, worst and best seed per method, and how often a method loses money."""
    groups = by_seed.groupby("method", sort=False)
    table = groups.agg(
        seeds=("profit_gain", "size"),
        average_gain=("profit_gain", "mean"),
        worst_seed=("profit_gain", "min"),
        best_seed=("profit_gain", "max"),
        seeds_with_a_loss=("profit_gain", lambda gain: int((gain < 0).sum())),
        average_share_of_possible=("share_of_possible_gain", "mean"),
        average_revenue_change=("revenue_change", "mean"),
        average_changes_that_lose=("changes_that_lose", "mean"),
        average_changed=("changed", "mean"),
        average_at_a_limit=("changed_prices_at_a_limit", "mean"),
        limits_broken=("limits_broken", "sum"),
    )
    return table.reset_index()


def count_holds(decisions: pd.DataFrame, dataset: str) -> pd.DataFrame:
    """Decisions of our engine by outcome. The same product in two seeds counts twice."""
    part = decisions[decisions["method"] == "engine"]
    part = part.assign(product=part["seed"].astype(str) + "/" + part["sku"])
    reason = part["hold_reason"].where(~part["changed"], "price changed")
    part = part.assign(reason=reason)
    # Counted once per product, on its first week, if the outcome was the same in all weeks.
    same = part.groupby("product")["reason"].transform("nunique").eq(1)
    part["always"] = same & ~part.duplicated("product")
    table = part.groupby(reason.rename("outcome")).agg(
        decisions=("sku", "size"),
        products_in_some_week=("product", "nunique"),
        products_in_every_week=("always", "sum"),
    )
    table = table.sort_values("decisions", ascending=False).reset_index()
    return table.assign(share=table["decisions"] / len(part), dataset=dataset)


def count_limits(decisions: pd.DataFrame, dataset: str) -> pd.DataFrame:
    """Changed prices per method that a limit stopped. One price can meet several limits."""
    changed = decisions[decisions["changed"]]
    rows = []
    for method, part in changed.groupby("method"):
        for name in LIMITS:
            hits = part["active_limits"].str.split(";").map(lambda names, n=name: n in names)
            rows.append((dataset, method, name, int(hits.sum()), float(hits.mean())))
    return pd.DataFrame(rows, columns=["dataset", "method", "limit", "prices", "share"])


def gate(frozen: pd.DataFrame, seeds: pd.DataFrame, wanted: int) -> pd.DataFrame:
    """The conditions of Phase 5. Every method must respect the limits."""
    broken = int(frozen["limits_broken"].sum() + seeds["limits_broken"].sum())
    gain = frozen.set_index("method").loc["engine", "profit_gain"]
    row = seeds.set_index("method").loc["engine"]
    lines = [
        ("no_limit_broken", f"{broken} broken", broken == 0),
        ("frozen_dataset_beats_keep", f"{gain:+.2%}", gain > 0),
        (f"average_of_{wanted}_seeds_beats_keep", f"{row['average_gain']:+.2%}",
         row["average_gain"] > 0 and row["seeds"] == wanted),
    ]  # fmt: skip
    table = pd.DataFrame(lines, columns=["check", "result", "passed"])
    table["passed"] = table["passed"].map({True: "PASS", False: "FAIL"})
    return table


def score_all() -> dict[str, pd.DataFrame]:
    frozen, seeds = score_frozen().assign(seed="frozen"), load_seeds()
    by_seed = pd.concat(
        [summarise(table).assign(seed=seed) for seed, table in seeds.items()], ignore_index=True
    )
    comparison, spread = summarise(frozen), across_seeds(by_seed)
    pooled = pd.concat(seeds.values(), ignore_index=True)
    return {
        "pricing_comparison": comparison,
        "pricing_seeds": spread,
        "pricing_by_seed": by_seed,
        "pricing_holds": pd.concat(
            [count_holds(frozen, "frozen"), count_holds(pooled, "all seeds")]
        ),
        "pricing_limits": pd.concat(
            [count_limits(frozen, "frozen"), count_limits(pooled, "all seeds")]
        ),
        "phase5_gate": gate(comparison, spread, len(load_config("optimize")["seeds"])),
    }


def run() -> int:
    """Part of `pricing.cli evaluate`. Fails if a gate fails."""
    if not (MODELS_DIR / "forecast_forest.joblib").is_file():
        print("\nNo saved models: run `pricing.cli train` to score prices.")
        return 0
    missing = sorted(set(load_config("optimize")["seeds"]) - set(load_seeds()))
    if missing:
        from pricing.evaluate.seeds import run_seeds

        print(f"\nRunning {len(missing)} missing or outdated seeds, about 10 seconds each.")
        run_seeds(missing)
    result = score_all()
    for name, table in result.items():
        table.to_csv(
            REPORTS_DIR / f"{name}.csv", index=False, float_format="%.6g", lineterminator="\n"
        )
    for name in ("pricing_comparison", "pricing_seeds", "pricing_holds", "phase5_gate"):
        print(f"\n{name}:\n{result[name].round(4).to_string(index=False)}")
    return int((result["phase5_gate"]["passed"] == "FAIL").any())
