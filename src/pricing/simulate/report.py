"""Describe the generated files: data card, pattern plot and file fingerprints."""

import hashlib
import zipfile
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from pricing.simulate.world import WEEKDAYS, World  # noqa: E402

COLOURS = {"Counter": "#257de0", "Online": "#e0662a"}
INK, SOFT, GRID = "#191919", "#666666", "#e7e7e7"


def fingerprint(path: Path) -> str:
    """SHA-256 of a CSV file, or of the cells of an XLSX file, whose own bytes hold a clock time."""
    if path.suffix == ".xlsx":
        with zipfile.ZipFile(path) as book:
            return hashlib.sha256(book.read("xl/worksheets/sheet1.xml")).hexdigest()
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fingerprints(folder: Path, patterns: tuple[str, ...]) -> pd.DataFrame:
    """One row per generated file."""
    files = sorted(p for pattern in patterns for p in folder.glob(pattern))
    return pd.DataFrame(
        {
            "file": [p.relative_to(folder).as_posix() for p in files],
            "sha256": [fingerprint(p) for p in files],
        }
    )


def plot_patterns(pos: pd.DataFrame, online: pd.DataFrame, world: World, path: Path) -> None:
    """Weekday, month and Eid patterns of the dates and lines written in the raw files."""
    created = pd.to_datetime(online["Created At"]).dt.tz_convert("Asia/Karachi")
    dates = {
        "Counter": pos.loc[pos["kind"] == "sale", "when"].dt.normalize(),
        "Online": created.dt.tz_localize(None).dt.normalize(),
    }
    daily = {k: v.value_counts().reindex(world.days, fill_value=0) for k, v in dates.items()}
    open_days = ~world.closed
    normal = open_days & ~world.sale_day
    eids = np.flatnonzero(world.closed & ~np.roll(world.closed, 1))
    offsets = np.arange(-35, 22)
    size = {"month": 12, "weekday": 7}

    figure, axes = plt.subplots(1, 3, figsize=(14, 4.2), sharey=True, layout="constrained")
    for name, lines in daily.items():
        weekday = lines[normal].groupby(lambda d: d.day_of_week).mean()
        month = lines[normal].groupby(lambda d: d.month).mean()
        around = np.mean([lines.to_numpy()[eid + offsets] for eid in eids], axis=0)
        smooth = pd.Series(around).rolling(3, center=True, min_periods=1).mean()
        style = {"color": COLOURS[name], "linewidth": 2, "label": name}
        axes[0].plot(range(size["weekday"]), weekday, marker="o", markersize=8, **style)
        axes[1].plot(range(1, size["month"] + 1), month, marker="o", markersize=8, **style)
        axes[2].plot(offsets, smooth, **style)
    axes[0].set_xticks(range(7), WEEKDAYS)
    axes[1].set_xticks(range(1, 13), list("JFMAMJJASOND"))
    axes[2].axvspan(0, 2, color=GRID, zorder=0)
    axes[2].text(3, 0.3, "closed", color=SOFT, fontsize=9)
    axes[2].set_xlabel("days from Eid (average of 4, 3-day mean)", color=SOFT)
    for axis, title in zip(axes, ("By weekday", "By month", "Around Eid"), strict=True):
        axis.set_title(title, loc="left", color=INK, fontsize=12)
        axis.grid(axis="y", color=GRID, linewidth=0.8)
        axis.set_axisbelow(True)
        axis.tick_params(colors=SOFT, length=0)
        axis.spines[["top", "right", "left"]].set_visible(False)
        axis.spines["bottom"].set_color(GRID)
        axis.set_ylim(bottom=0)
    axes[0].set_ylabel("bill or order lines per day", color=SOFT)
    axes[0].legend(frameon=False, labelcolor=INK, loc="lower left")
    figure.suptitle(
        "Patterns in the raw files (simulated data; online sale days left out of the first two)",
        x=0.01, ha="left", color=INK, fontsize=13,
    )  # fmt: skip
    path.parent.mkdir(parents=True, exist_ok=True)
    figure.savefig(path, dpi=130, metadata={"Software": None})
    plt.close(figure)


def markdown_table(table: pd.DataFrame) -> str:
    rows = [table.columns, ["---"] * len(table.columns), *table.astype(str).to_numpy()]
    return "\n".join("| " + " | ".join(row) + " |" for row in rows)


def write_data_card(world, ledger, mess, realism: pd.DataFrame, path: Path) -> None:
    """Row counts, date range, mess rates and the outcome of the realism test."""
    done = ledger[(ledger["channel"] == "counter") | (ledger["outcome"] == "completed")]
    placed = ledger[ledger["kind"] == "sale"]
    pos, tables = mess.exports.pos, mess.exports
    # Overlapping files repeat lines of the next file.
    repeated = int((mess.log["error_type"] == "exact_duplicate").sum())
    counts = pd.DataFrame(
        [
            ("pos/", len(mess.pos_files), len(pos) + repeated),
            ("online/orders_export.csv", 1, len(tables.online)),
            ("inventory/stock_register.xlsx", 1, len(tables.stock)),
            ("inventory/purchases.xlsx", 1, len(tables.purchases)),
            ("catalog/item_list.csv", 1, len(tables.items)),
            ("competitors/snapshots_*.csv", 24, len(tables.snapshots)),
        ],
        columns=["source", "files", "data rows"],
    )
    rates = mess.rates.assign(
        measured=[
            f"{row.injected / row.base:.2%}" if row.configured < 1 else row.injected
            for row in mess.rates.itertuples()
        ],
        configured=[f"{c:.2%}" if c < 1 else int(c) for c in mess.rates["configured"]],
    ).drop(columns="expected")
    held = realism[(realism["group"] == "held_out") & (realism["verdict"] != "not compared")]
    text = f"""# Data card (simulated dataset)

Written by `python -m pricing.cli generate`. **All sales are simulated.** Product models and today's
prices are real; demand patterns come from a shopkeeper interview and real Pakistani orders;
elasticities, costs and stock are assumed.

- Period: {world.days[0].date()} to {world.days[-1].date()} ({len(world.days)} days), closed on
  {int(world.closed.sum())} Eid days, {int(world.sale_day.sum())} online sale days
- Products: {len(world.products)} in {world.products["category"].nunique()} categories
- Units ordered: {placed["quantity"].sum():,} ({placed["quantity"].sum() / len(world.days):.1f} a day)
- Units in completed sales: {done["quantity"].sum():,}
  ({done["quantity"].sum() / len(world.days):.1f} a day)

## Files
{markdown_table(counts)}

## Injected mess
POS formats (banner, subtotals, page numbers, two layouts) affect every file. Online times are all in
UTC and all online titles differ from the till's names.

{markdown_table(rates)}

## Realism test, held-out group
Not used to set the simulator, except that units per order had been seen before the chance of a
second unit was chosen, so it is weak evidence. All rows are in `reports/realism.csv`.

{markdown_table(held[["statistic", "part", "real", "simulated", "ratio", "verdict", "note"]])}

![Patterns](raw_patterns.png)
"""  # noqa: E501
    path.write_text(text, encoding="utf-8", newline="\n")
