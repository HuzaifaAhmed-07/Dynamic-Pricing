import numpy as np
import pandas as pd
import pytest

from pricing.calibrate import stats
from pricing.calibrate.load import find_reference_file, load_orders
from pricing.config import load_config

SETTINGS = load_config("calibrate")
DAYS = pd.date_range("2016-07-01", "2018-06-30")


def test_load_keeps_only_valid_computing_lines(tmp_path):
    path = tmp_path / "orders.csv"
    header = (
        "status,created_at,sku,price,qty_ordered,increment_id,category_name_1,"
        "discount_amount,payment_method"
    )
    rows = [
        "complete,7/1/2016,a,100,1,1,Computing,0,cod",
        "canceled,7/2/2016,a,100,2,2,Computing,10,Payaxis",
        "pending,7/2/2016,b,100,1,3,Computing,0,customercredit",
        "complete,7/2/2016,b,0,1,4,Computing,0,cod",
        "complete,7/3/2016,c,100,1,5,Books,0,cod",
        ",,,,,,,,",
    ]
    path.write_text("\n".join([header, *rows]), encoding="utf-8")
    orders, log, first, last = load_orders(path, SETTINGS)
    assert orders["order_id"].tolist() == ["1", "2", "3"]
    assert orders["payment_type"].tolist() == ["cash_on_delivery", "prepaid", "internal"]
    assert orders["outcome"].fillna("open").tolist() == ["completed", "cancelled", "open"]
    # No silent drops: every removed row is in the log.
    assert log["rows_in"].iloc[0] - log["removed"].sum() == len(orders)
    # Days without orders in this category still count, so the range covers all categories.
    assert (first.day, last.day) == (1, 3)


def test_empty_download_is_a_clear_error(tmp_path):
    (tmp_path / "orders.csv").touch()
    with pytest.raises(FileNotFoundError, match="Kaggle"):
        find_reference_file(tmp_path)


def test_spikes_are_found_and_kept_out_of_the_weekday_pattern():
    true = np.array([1.2, 1.0, 1.0, 1.0, 1.1, 0.9, 0.8])
    daily = pd.Series(100 * true[DAYS.day_of_week], index=DAYS)
    sale_day = pd.Timestamp("2017-11-24")
    daily[sale_day] = 2000
    spikes = stats.find_sale_spikes(daily, 29, 3)
    assert spikes[spikes].index.tolist() == [sale_day]
    pattern = stats.weekday_pattern(daily, ~spikes.to_numpy(), 29)
    assert list(pattern.values()) == pytest.approx(true, abs=0.01)


def test_monthly_pattern_ignores_growth():
    """Without removing growth, later months would look busier than they are."""
    true = np.array([1.0, 1.0, 1.0, 0.8, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.2, 1.0])
    years = (DAYS.year * 12 + DAYS.month - (2016 * 12 + 7)) / 12
    daily = pd.Series(50 * true[DAYS.month - 1] * 1.5**years, index=DAYS)
    factors, growth = stats.monthly_pattern(daily, np.ones(len(daily), dtype=bool))
    assert list(factors.values()) == pytest.approx(true, abs=0.002)
    assert growth == pytest.approx(0.5, abs=0.001)


def test_eid_window():
    days = pd.date_range("2017-06-01", "2017-07-10")
    near = days[stats.near_eid(days, ["2017-06-26"], before=14, after=3)]
    assert (near[0], near[-1]) == (pd.Timestamp("2017-06-12"), pd.Timestamp("2017-06-29"))


def test_sku_statistics_count_days_without_sales():
    days = pd.date_range("2017-01-01", periods=100)
    orders = pd.DataFrame(
        {"sku": "a", "date": [days[0], days[0], days[99]], "quantity": 1.0, "is_sale_day": False}
    )
    spikes = pd.Series(False, index=days)
    result = stats.sku_day_statistics(orders, spikes, min_active_days=90).iloc[0]
    assert result["daily_units"] == pytest.approx(0.03)
    assert result["zero_share"] == pytest.approx(0.98)
    full = np.array([2, 1] + [0] * 98)
    assert result["variability"] == pytest.approx(full.std() / full.mean())
    assert stats.sku_day_statistics(orders, spikes, min_active_days=101).empty


def test_bands_only_group_similar_sellers():
    skus = pd.DataFrame(
        {"daily_units": [0.01, 0.06, 0.07], "zero_share": [0.9, 0.5, 0.7], "variability": 1.0}
    )
    bands = stats.summarise_bands(skus, [0.05, 0.1])
    assert bands["0.05-0.1"] == {
        "skus": 2,
        "median_zero_share": 0.6,
        "median_variability": 1.0,
    }
    assert bands["0.1 and over"] == {"skus": 0}


def test_every_calibration_value_has_a_source_and_row_count():
    entries = load_config("calibration")
    for name, entry in entries.items():
        assert entry["rows"] > 0, name
        assert entry["source"] and entry["method"], name
        assert entry["category"] == "Computing", name
        assert entry["group"] in {"fitted", "held_out", "information"}, name
    held_out = {name for name, entry in entries.items() if entry["group"] == "held_out"}
    assert held_out == {
        "units_per_order",
        "top_20_percent_share",
        "sku_day_bands",
        "category_day",
    }
    for name in ("cancelled_rate", "refunded_or_returned_rate"):
        assert set(entries[name]["value"]) == {"normal_days", "sale_days"}
