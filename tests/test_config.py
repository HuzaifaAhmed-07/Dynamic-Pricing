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


def test_shop_matches_the_spec():
    settings, simulator = load_config("settings"), load_config("simulator")
    categories = simulator["categories"]
    assert set(categories) == set(settings["categories"])
    assert len(categories) == 8
    assert sum(c["skus"] for c in categories.values()) == 60
    assert sum(c["unit_share"] for c in categories.values()) == pytest.approx(1)
    top_two = sorted(categories, key=lambda name: -categories[name]["unit_share"])[:2]
    assert set(top_two) == {"mice", "mouse_pads"}
    assert all(c["elasticity"] < -1 for c in categories.values())  # margin = 1/|e| below 100%
    assert simulator["items_per_day"] == 18


def test_ram_is_excluded_from_pricing_because_of_the_shock():
    assert load_config("settings")["excluded_categories"] == {"ram": "supply price shock"}
    multiplier = load_config("simulator")["supply_shock"]["final_cost_multiplier"]
    assert 2 <= multiplier["ram"] <= 2.5
    assert 1 < multiplier["usb_drives"] < multiplier["ram"]


def test_scraper_covers_the_shop_categories_politely():
    scrape = load_config("scrape")
    assert scrape["min_seconds_between_requests"] >= 3
    assert scrape["stores"]["junaidtech"]["max_product_pages"] <= 100
    for store in ("techarc", "techmatched"):
        assert set(scrape["stores"][store]["categories"]) == set(
            load_config("settings")["categories"]
        )


def test_missing_config_is_a_clear_error():
    with pytest.raises(FileNotFoundError, match="nope.yaml"):
        load_config("nope")


def test_online_outcome_rates():
    rates = load_config("simulator")["order_outcome_rates"]
    assert rates["counter"] == {"returned": 0.01}
    measured = load_config("calibration")[rates["online"]["cancelled"]]
    assert measured["group"] == "fitted"
    assert measured["value"]["normal_days"] == pytest.approx(0.12, abs=0.005)
    assert rates["online"]["refused_or_returned"] == 0.05


def test_sale_days_are_in_the_calendar_and_never_on_closed_days():
    calendar = load_config("calendar")
    sale_days = calendar["online_sale_days"]
    assert [sum(d.year == year for d in sale_days) for year in (2025, 2026)] == [12, 12]
    assert date(2025, 11, 11) in sale_days
    assert not set(sale_days) & set(calendar["closed_days"])
