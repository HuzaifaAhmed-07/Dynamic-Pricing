"""Command line entry point: `uv run python -m pricing.cli <command>`."""

import argparse
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class Command:
    """One pipeline step. `run` stays None until its phase is built."""

    help: str
    phase: str
    run: Callable[[], int | None] | None = None  # returns an exit code, None means success


def run_scrape() -> int:
    from pricing.scrape.run import run

    return run()


def run_calibrate() -> None:
    from pricing.calibrate.run import run

    run()


def run_generate() -> int:
    from pricing.simulate.run import run

    return run()


def run_clean() -> None:
    from pricing.clean.run import run

    run()


def run_features() -> None:
    from pricing.features.features import run

    run()


def run_train() -> None:
    from pricing.models.run import run

    run()


def run_evaluate() -> int:
    from pricing.evaluate import cleaning, models, pricing

    return max(cleaning.run(), models.run(), pricing.run())


def run_optimize() -> None:
    from pricing.optimize.run import run

    run()


# In pipeline order, which is also the order used by `all`.
COMMANDS: dict[str, Command] = {
    "scrape": Command("collect today's competitor prices", "1A", run_scrape),
    "calibrate": Command("measure demand patterns on the reference orders", "1A", run_calibrate),
    "generate": Command("simulate the shop and write data/raw", "1B", run_generate),
    "clean": Command("turn data/raw into data/clean", "2", run_clean),
    "features": Command("build the feature table", "3", run_features),
    "train": Command("train the forecast and elasticity models", "4", run_train),
    "evaluate": Command("score cleaning, forecasts, elasticities and prices", "2", run_evaluate),
    "optimize": Command("recommend prices", "5", run_optimize),
}


def build_parser() -> argparse.ArgumentParser:
    """Create the parser with one subcommand per pipeline step, plus `all`."""
    parser = argparse.ArgumentParser(prog="pricing", description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True, metavar="command")
    for name, command in COMMANDS.items():
        subparsers.add_parser(name, help=command.help)
    subparsers.add_parser("all", help="run every step in order")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the chosen command and return the exit code."""
    chosen = build_parser().parse_args(argv).command
    names = list(COMMANDS) if chosen == "all" else [chosen]

    # Check first, so `all` never stops halfway because a step does not exist.
    missing = [name for name in names if COMMANDS[name].run is None]
    if missing:
        for name in missing:
            print(f"{name}: not built yet (Phase {COMMANDS[name].phase})", file=sys.stderr)
        return 1

    for name in names:
        code = COMMANDS[name].run() or 0
        # An unreachable store must not stop the rest of the pipeline.
        if code and not (chosen == "all" and name == "scrape"):
            return code
    return 0


if __name__ == "__main__":
    sys.exit(main())
