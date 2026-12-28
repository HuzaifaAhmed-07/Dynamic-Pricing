"""Project folders.

The sealed answer key is left out on purpose. Its path lives in `pricing.simulate`, so that
cleaning, modelling and the apps have no ready-made way to reach it.
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

CONFIG_DIR = ROOT / "config"
RAW_DIR = ROOT / "data" / "raw"
CLEAN_DIR = ROOT / "data" / "clean"
REFERENCE_DIR = ROOT / "data" / "reference"
REPORTS_DIR = ROOT / "reports"
MODELS_DIR = ROOT / "models"
