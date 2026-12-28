from datetime import date

import pytest

from pricing.config import load_config


def test_settings_match_the_plan():
    settings = load_config("settings")
    assert settings["seed"] == 42
    assert settings["timezone"] == "Asia/Karachi"
    assert settings["forecast"]["horizon_days"] == 7


def test_simulation_covers_730_days():
    simulation = load_config("settings")["simulation"]
    assert simulation["start_date"] == date(2024, 12, 1)
    assert (simulation["end_date"] - simulation["start_date"]).days + 1 == 730


def test_calendar_matches_the_spec():
    assert load_config("calendar")["events"] == {
        "ramadan_start": [date(2025, 3, 2), date(2026, 2, 19)],
        "eid_ul_fitr": [date(2025, 3, 31), date(2026, 3, 21)],
        "eid_ul_adha": [date(2025, 6, 7), date(2026, 5, 27)],
    }


def test_missing_config_is_a_clear_error():
    with pytest.raises(FileNotFoundError, match="nope.yaml"):
        load_config("nope")
