"""Load the YAML files in `config/`."""

from typing import Any

import yaml

from pricing.paths import CONFIG_DIR


def load_config(name: str) -> dict[str, Any]:
    """Return `config/<name>.yaml` as a dictionary."""
    path = CONFIG_DIR / f"{name}.yaml"
    if not path.is_file():
        raise FileNotFoundError(f"Config file not found: {path}")
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Config file must contain key: value pairs: {path}")
    return data
