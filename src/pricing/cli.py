"""Command line entry point: `uv run python -m pricing.cli <command>`."""

import argparse
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class Command:
    """One pipeline step."""

    help: str
    run: Callable[[], int | None]  # returns an exit code, None means success


def run_scrape() -> int:
    from pricing.scrape.run import run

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


def run_optimize() -> None:
    from pricing.optimize.run import run

    run()


# In pipeline order, which is also the order used by `all`.
COMMANDS: dict[str, Command] = {
    "scrape": Command("collect today's competitor prices", run_scrape),
    "clean": Command("turn data/raw into data/clean", run_clean),
    "features": Command("build the feature table", run_features),
    "train": Command("train the forecast and elasticity models", run_train),
    "optimize": Command("recommend prices", run_optimize),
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

    for name in names:
        code = COMMANDS[name].run() or 0
        # An unreachable store must not stop the rest of the pipeline.
        if code and not (chosen == "all" and name == "scrape"):
            return code
    return 0


if __name__ == "__main__":
    sys.exit(main())
