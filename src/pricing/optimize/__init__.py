"""Recommend prices within business limits (Phase 5)."""

from pricing.paths import MODELS_DIR

# What the engine knows about each product. Here so the apps can read it without loading the models.
INPUTS_FILE = MODELS_DIR / "decision_inputs.parquet"
