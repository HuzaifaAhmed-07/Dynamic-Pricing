"""Repeat the whole pipeline on other simulated shops: `python -m pricing.evaluate.seeds`.

Each seed is a new shop with other prices, demand, stock-outs and mess, and with its own true
elasticities. Model settings are those chosen on the frozen dataset. Everything is written under
the answer key's own folder; the frozen dataset is only read, and checked before and after.
"""

import argparse
import json
import os
import time

import pandas as pd
from joblib import Parallel, delayed

from pricing.clean.run import clean
from pricing.config import load_config
from pricing.evaluate.pricing import rules_version, score_shop, seed_folder
from pricing.features.features import build_features
from pricing.models import elasticity as el
from pricing.models.forecast import LEARNERS, fit
from pricing.paths import MODELS_DIR, RAW_DIR
from pricing.simulate.report import fingerprints
from pricing.simulate.run import MANIFEST, SIMULATED_FILES, generate


def frozen_state() -> pd.DataFrame:
    """Fingerprints of the frozen files. A difference from the manifest is reported, not hidden."""
    state = fingerprints(RAW_DIR, SIMULATED_FILES)
    if not state.equals(pd.read_csv(MANIFEST)):
        print(f"WARNING: data/raw does not match {MANIFEST.name}. These runs do not read it.")
    return state


def run_seed(seed: int, threads: int, scenario: str = "A") -> dict[str, float]:
    """One shop from simulation to scored prices. Returns seconds per step."""
    os.environ["OMP_NUM_THREADS"] = str(threads)  # used by boosting
    settings, config = load_config("settings"), load_config("models")
    if seed == settings["seed"]:
        raise ValueError("this seed is the frozen dataset")
    folder, clock, seconds = seed_folder(seed, scenario), time.perf_counter(), {}

    def lap(name: str) -> None:
        nonlocal clock
        seconds[name] = round(time.perf_counter() - clock, 1)
        clock = time.perf_counter()

    change = {k: v for k, v in load_config("scenarios")[scenario].items() if k != "label"}
    world, _, _ = generate(seed, folder / "raw", folder / "truth", change)
    lap("generate")
    calendar = load_config("calendar")
    tables = clean(folder / "raw", load_config("clean"), calendar, settings).tables
    lap("clean")
    daily = tables["sku_day"]
    features = build_features(
        daily, tables["competitor_prices"], tables["items"], calendar, load_config("features")
    )
    lap("features")
    chosen = json.loads((MODELS_DIR / "metadata.json").read_text("utf-8"))["chosen_settings"]
    train = features[~features["is_test"]]
    models = {
        kind: fit(kind, train, chosen[kind], settings["categories"], settings["seed"], threads)
        for kind in LEARNERS
    }
    rows = el.elasticity_table(
        features, config["elasticity"], list(settings["excluded_categories"])
    )
    estimates = el.category_estimates(rows, config["elasticity"])
    lap("train")
    decisions = score_shop(features, daily, models, estimates, world)
    decisions.assign(rules=rules_version()).to_parquet(folder / "decisions.parquet", index=False)
    lap("score")
    return seconds


def run_seeds(seeds: list[int], jobs: int = 3, scenario: str = "A") -> None:
    """Run several shops at the same time and check that the frozen files did not change."""
    before = frozen_state()
    threads = max(1, ((os.cpu_count() or 2) - 2) // jobs)
    times = Parallel(n_jobs=jobs)(delayed(run_seed)(seed, threads, scenario) for seed in seeds)
    print(pd.DataFrame(times, index=pd.Index(seeds, name="seed")).to_string())
    if not fingerprints(RAW_DIR, SIMULATED_FILES).equals(before):
        raise SystemExit("The frozen dataset changed during the runs!")
    print("The runs did not change the frozen dataset.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seeds", type=int, nargs="*", default=load_config("optimize")["seeds"])
    parser.add_argument("--jobs", type=int, default=3, help="shops at the same time")
    chosen = parser.parse_args()
    run_seeds(chosen.seeds, chosen.jobs)


if __name__ == "__main__":
    main()
