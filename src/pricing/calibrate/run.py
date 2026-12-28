"""Measure the reference orders and write config/calibration.yaml."""

import yaml

from pricing.calibrate.load import find_reference_file, load_orders
from pricing.calibrate.stats import measure_all
from pricing.config import load_config
from pricing.paths import CONFIG_DIR, REPORTS_DIR

SOURCE = "Kaggle zusmani/pakistans-largest-ecommerce-dataset, {first} to {last}"
HEADER = """\
# Written by `python -m pricing.cli calibrate`. Do not edit by hand.
# group: fitted      = may set simulator parameters
#        held_out    = only for the realism test, never for setting parameters
#        information = context for the report
"""


def run() -> None:
    """Write the calibration values and the log of removed rows."""
    settings = load_config("calibrate")
    orders, log, first, last = load_orders(find_reference_file(), settings)
    entries = measure_all(
        orders, first, last, settings, load_config("calendar")["reference_period_eid"]
    )
    source = SOURCE.format(first=first.date(), last=last.date())
    for entry in entries.values():
        entry.update(source=source, category=settings["category"])

    REPORTS_DIR.mkdir(exist_ok=True)
    log.to_csv(REPORTS_DIR / "calibration_log.csv", index=False, lineterminator="\n")
    text = HEADER + yaml.safe_dump(entries, sort_keys=False, allow_unicode=True, width=100)
    (CONFIG_DIR / "calibration.yaml").write_text(text, encoding="utf-8", newline="\n")
    print(log.to_string(index=False))
    print(f"Wrote {len(entries)} calibration values from {len(orders):,} order lines")
