"""Wrong-assumption check: `python -m pricing.evaluate.scenarios`.

Does the engine still help in shops that break the assumptions behind it? Scenarios B and C were
designed after seeing the Phase 5 result, and each is run once. See Phase 8 in docs/PLAN.md.
"""

import pandas as pd

from pricing.config import load_config
from pricing.evaluate.pricing import across_seeds, load_seeds, seed_folder, summarise
from pricing.evaluate.seeds import run_seeds
from pricing.paths import REPORTS_DIR

NOTE = "designed after seeing the Phase 5 result"


def compare_scenarios(decisions: dict[str, dict[int, pd.DataFrame]]) -> dict[str, pd.DataFrame]:
    """`decisions` holds, per scenario and seed, every pricing decision."""
    labels = load_config("scenarios")
    tables, by_seed = [], []
    for name, seeds in decisions.items():
        each = pd.concat([summarise(t).assign(seed=s) for s, t in seeds.items()], ignore_index=True)
        gains = each.pivot(index="seed", columns="method", values="profit_gain")
        table = across_seeds(each)
        ours = gains["engine"]
        table["engine_better_in_seeds"] = [
            None if method == "engine" else int((ours > gains[method]).sum())
            for method in table["method"]
        ]
        note = "Phase 5 result, for reference" if name == "A" else NOTE
        front = {"scenario": name, "description": labels[name]["label"], "note": note}
        tables.append(pd.DataFrame(front, index=table.index).join(table))
        by_seed.append(each.assign(scenario=name))
    return {
        "wrong_assumptions": pd.concat(tables, ignore_index=True),
        "wrong_assumptions_by_seed": pd.concat(by_seed, ignore_index=True),
    }


def main() -> None:
    seeds = load_config("optimize")["seeds"]
    for name in ("B", "C"):
        done = [s for s in seeds if (seed_folder(s, name) / "decisions.parquet").is_file()]
        if len(done) == len(seeds):
            print(f"Scenario {name} was already run. It is run once only.")
        else:
            run_seeds([s for s in seeds if s not in done], scenario=name)
    decisions = {name: load_seeds(name) for name in ("A", "B", "C")}
    if any(len(found) != len(seeds) for found in decisions.values()):
        raise SystemExit("Some seeds are missing or were made with other rules. Nothing written.")
    result = compare_scenarios(decisions)
    for name, table in result.items():
        table.to_csv(
            REPORTS_DIR / f"{name}.csv", index=False, float_format="%.6g", lineterminator="\n"
        )
    columns = ["scenario", "method", "average_gain", "worst_seed", "best_seed", "seeds_with_a_loss",
               "average_share_of_possible", "average_changed", "engine_better_in_seeds",
               "limits_broken"]  # fmt: skip
    print(result["wrong_assumptions"][columns].round(4).to_string(index=False))


if __name__ == "__main__":
    main()
