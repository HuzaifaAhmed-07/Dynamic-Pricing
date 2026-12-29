"""Real-data check on small made-up orders where the right answer is known."""

import numpy as np
import pandas as pd
import pytest

from pricing import real_data as rd
from pricing.config import load_config
from pricing.features.features import FEATURES, week_starts
from pricing.models import elasticity as el
from pricing.models import forecast as fc

RULES, FEATURE_RULES = load_config("real_data"), load_config("features")
MODELS = load_config("models")
DAYS = pd.date_range("2016-07-01", "2018-08-28")


def orders(slope: float = -2.0, products: int = 12) -> pd.DataFrame:
    """One line per product and day with sales; a new price every 25 days."""
    rng = np.random.default_rng(3)
    parts = []
    for number in range(products):
        log_price = np.repeat(rng.normal(0, 0.12, len(DAYS) // 25 + 1), 25)[: len(DAYS)]
        parts.append(pd.DataFrame({
            "date": DAYS, "sku": f"s{number}", "category": "Books",
            "price": (500 * np.exp(log_price)).round(),
            "quantity": rng.poisson(1.5 * np.exp(slope * log_price)).astype(float),
        }))  # fmt: skip
    lines = pd.concat(parts, ignore_index=True)
    return lines[lines["quantity"] > 0].reset_index(drop=True)


def test_removed_lines_are_all_in_the_log(tmp_path):
    header = ("status,created_at,sku,price,qty_ordered,increment_id,category_name_1,"
              "discount_amount,payment_method")  # fmt: skip
    rows = ["canceled,7/1/2016,a,100,1,1,Books,0,cod", "complete,7/2/2016,a,0,1,2,Books,0,cod",
            "complete,7/2/2016,a,100,500,3,Books,0,cod", r"complete,7/2/2016,a,100,1,4,\N,0,cod",
            "complete,7/4/2016,,100,1,5,Books,0,cod", ",,,,,,,,"]  # fmt: skip
    path = tmp_path / "orders.csv"
    path.write_text("\n".join([header, *rows]), encoding="utf-8")
    lines, log, per_day = rd.load_lines(path, RULES)
    assert len(lines) == 1  # the cancelled order stays: it was demand
    assert log["removed"].tolist() == [1, 1, 1, 1, 1]
    assert log["rows_in"].iloc[0] - log["removed"].sum() == len(lines)
    assert per_day.tolist() == [1, 3, 0, 1]


def test_product_qualifies_only_from_past_orders():
    starts = week_starts(DAYS)
    good = rd.eligible_products(orders(products=2), starts, RULES)["s0"]
    first = good.idxmax()
    assert not good.iloc[0] and good.iloc[-1]
    past = orders(products=2).query("sku == 's0' and date < @first")
    assert len(past) >= 30 and past["price"].nunique() >= 3
    earlier = past[past["date"] < first - pd.Timedelta(days=7)]
    weeks = ((earlier["date"] - starts[0]).dt.days // 7).nunique()
    assert len(earlier) < 30 or earlier["price"].nunique() < 3 or weeks < 8


def test_future_orders_change_no_feature_and_no_selection():
    lines, day = orders(products=4), pd.Timestamp("2018-03-06")
    later = lines["date"] > day
    changed = lines.assign(
        quantity=lines["quantity"].where(~later, 9), price=lines["price"].where(~later, 9999)
    )
    changed = changed[~later | (changed["sku"] != "s1")]
    tables = [rd.weekly_table(t, DAYS, RULES, FEATURE_RULES)[0] for t in (lines, changed)]
    columns = ["week_start", "sku", *FEATURES, "eligible", "usable"]
    before, after = (
        t.loc[t["forecast_day"] <= day, columns].reset_index(drop=True) for t in tables
    )
    pd.testing.assert_frame_equal(before, after)
    assert before["usable"].any()


def test_known_elasticity_is_recovered_and_models_run_without_stock_or_competitors():
    lines = orders()
    per_day = lines.groupby("date").size().reindex(DAYS, fill_value=0)
    table, good = rd.weekly_table(lines, DAYS, RULES, FEATURE_RULES)
    rows = rd.elasticity_rows(table, good, lines, per_day, RULES, MODELS["elasticity"])
    assert not rows["is_test"].any()
    controls = MODELS["elasticity"]["controls"]
    found = el.fit_category(rows, "price_elasticity", controls)["estimate"]
    assert found == pytest.approx(-2.0, abs=0.25)
    for kind in fc.LEARNERS:
        setting = fc.settings_of(MODELS, kind)[0]
        model = fc.fit(kind, table[~table["is_test"]], setting, ["Books"], seed=1)
        final = table[table["is_test"] & table["usable"]]
        assert np.isfinite(fc.predict_rate(kind, model, final, ["Books"])).all()


def test_sale_spikes_are_found():
    daily = pd.Series(100.0, index=DAYS)
    daily["2017-11-24"] = 2000
    spikes = rd.find_sale_spikes(daily, window=91, times_median=3)
    assert spikes[spikes].index.tolist() == [pd.Timestamp("2017-11-24")]


def test_missing_download_is_a_clear_error(tmp_path):
    (tmp_path / "orders.csv").touch()
    with pytest.raises(FileNotFoundError, match="Kaggle"):
        rd.find_reference_file(tmp_path)
