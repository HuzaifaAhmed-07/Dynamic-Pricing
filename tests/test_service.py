"""What the dashboard needs from the service: the curve and the history."""

import pandas as pd
import pytest

from pricing import service
from pricing.paths import REPORTS_DIR

pytestmark = pytest.mark.skipif(
    not (service.INPUTS_FILE.is_file() and service.DAILY_FILE.is_file()),
    reason="no saved outputs here",
)
LIMITS = [{}, {"maximum_change": 0.04}, {"minimum_margin": 0.3}, {"maximum_competitor_gap": 0.5}]


@pytest.fixture(autouse=True)
def real_outputs():
    service.load.cache_clear()


@pytest.mark.parametrize("objective", service.OBJECTIVES)
@pytest.mark.parametrize("limits", LIMITS)
def test_best_allowed_point_of_the_curve_is_the_advice(objective, limits):
    """The chart and the engine may never disagree, for any product."""
    changed = 0
    for sku in service.load().items:
        found = service.curve(sku, limits, objective)
        advice = service.optimize(sku, limits, objective)
        points = found["points"]
        if advice["hold_reason"] == "no_allowed_price":
            assert found["allowed_low"] is None
        if advice["action"] == "HOLD":
            continue
        changed += 1
        allowed = points[points["price"].between(found["allowed_low"], found["allowed_high"])]
        best = allowed.loc[allowed[objective].idxmax()]
        assert best["price"] == found["best"] == advice["new_price"]
        assert best[f"{objective}_change"] == pytest.approx(advice["expected_gain"])
        assert best["profit"] == pytest.approx(advice["expected_profit_new"])
        today = points.set_index("price").loc[advice["current_price"]]
        assert today["profit_change"] == today["revenue_change"] == 0
        assert today["profit"] == pytest.approx(advice["expected_profit_now"])
    assert changed


def test_the_competitor_is_on_the_curve_and_ram_has_none():
    for sku, item in service.load().items.items():
        points = service.curve(sku)["points"]
        assert points.empty == (item["category"] == "ram")
        if len(points) and item["n_stores"]:
            assert points["price"].min() <= item["competitor_price"] <= points["price"].max()


def test_shop_totals_agree_with_the_report():
    report = pd.read_csv(REPORTS_DIR / "recommendations.csv", dtype={"sku": str})
    found = service.recommendations()
    assert found["to_change"] == (report["action"] == "CHANGE").sum()
    assert found["to_change"] + found["to_hold"] == len(report)
    gain = report["expected_profit_new"].sum() / report["expected_profit_now"].sum() - 1
    assert found["expected_gain"] == pytest.approx(gain, abs=1e-5)


def test_till_sample_shows_the_same_sales_before_and_after():
    raw, clean = service.till_sample("SalesReport_Oct-2026.csv", 50, 57)
    sales = [row for row in raw if row[1]]
    assert (len(raw), len(sales)) == (8, 6)
    assert [float(row[7]) for row in sales] == clean["amount"].tolist()
    assert clean["name"].notna().all()
    with pytest.raises(service.NotReady):
        service.till_sample("no_such_file.csv", 1, 2)


def test_curve_refuses_bad_input():
    with pytest.raises(service.InvalidLimit):
        service.curve("04760", {"maximum_change": 5})
    with pytest.raises(service.UnknownProduct):
        service.curve("99999")
    with pytest.raises(service.UnknownProduct):
        service.history("99999")


def test_history_agrees_with_the_clean_table_and_the_advice():
    daily = pd.read_parquet(service.DAILY_FILE)
    for sku in ("04760", "06890", "08050"):
        weeks, item = service.history(sku), service.load().items[sku]
        rows = daily[(daily["sku"] == sku) & (daily["date"] >= weeks["week_start"].iloc[0])]
        assert len(weeks) == 52
        assert weeks["units"].sum() == rows["units"].sum()
        assert weeks["week_start"].iloc[-1] + pd.Timedelta(days=7) == item["week_start"]
        assert weeks["price"].iloc[-1] == item["price"]
        assert weeks["competitor_price"].iloc[-1] == pytest.approx(item["competitor_price"])
        bad = rows[rows["status"] != "open"]["date"]
        flagged = weeks.loc[~weeks["full_week"], "week_start"]
        assert {(day - weeks["week_start"].iloc[0]).days // 7 for day in bad} == set(flagged.index)
