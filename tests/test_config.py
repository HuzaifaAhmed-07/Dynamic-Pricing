from datetime import date

import pytest

from pricing.config import load_config


def test_settings():
    settings = load_config("settings")
    assert settings["seed"] == 42
    assert settings["timezone"] == "Asia/Karachi"
    assert settings["forecast"]["horizon_days"] == 7


def test_sales_period_covers_730_days():
    period = load_config("settings")["sales_period"]
    assert period["start_date"] == date(2024, 12, 1)
    assert (period["end_date"] - period["start_date"]).days + 1 == 730


def test_eid_and_ramadan_dates():
    assert load_config("calendar")["events"] == {
        "ramadan_start": [date(2025, 3, 2), date(2026, 2, 19)],
        "eid_ul_fitr": [date(2025, 3, 31), date(2026, 3, 21)],
        "eid_ul_adha": [date(2025, 6, 7), date(2026, 5, 27)],
    }


def test_ram_is_excluded_from_pricing_because_of_the_shock():
    assert load_config("settings")["excluded_categories"] == {"ram": "supply price shock"}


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


def test_sale_days_are_in_the_calendar_and_never_on_closed_days():
    calendar = load_config("calendar")
    sale_days = calendar["online_sale_days"]
    assert [sum(d.year == year for d in sale_days) for year in (2025, 2026)] == [12, 12]
    assert date(2025, 11, 11) in sale_days
    assert not set(sale_days) & set(calendar["closed_days"])
