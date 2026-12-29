"""Phase 3 gate: nothing that happens after the forecast day may reach a feature."""

import numpy as np
import pandas as pd
import pytest

from pricing.clean.daily import build_sku_day
from pricing.config import load_config
from pricing.features.features import FEATURES, KEYS, OUTCOMES, build_features, is_available
from pricing.paths import CLEAN_DIR

CONFIG, CALENDAR = load_config("features"), load_config("calendar")
CLOSED = pd.DatetimeIndex(pd.to_datetime(CALENDAR["closed_days"]))
DAYS = pd.date_range("2024-12-01", "2026-11-30")
MISSING = pd.DatetimeIndex(["2025-02-23"])
TABLES = ("pos_lines", "online_lines", "stock", "purchases", "items", "competitor_prices")
REAL = [CLEAN_DIR / f"{name}.parquet" for name in TABLES]


def small_shop() -> dict[str, pd.DataFrame]:
    """Three products with random sales and a new price every 20 days."""
    rng = np.random.default_rng(42)
    skus = ["a", "b", "c"]
    grid = pd.MultiIndex.from_product([DAYS, skus], names=["date", "sku"]).to_frame(index=False)
    step = grid.groupby("sku").cumcount() // 20
    grid["rate"] = 1000.0 + 10 * (step * 37 % 11)
    open_days = grid[~grid["date"].isin(CLOSED)].reset_index(drop=True)
    sold = open_days[rng.random(len(open_days)) < 0.3].reset_index(drop=True)
    till = sold.assign(quantity=1.0, amount=sold["rate"], kind="sale")
    till = till[~till["date"].isin(MISSING)].reset_index(drop=True)
    web = sold.sample(frac=0.3, random_state=1).reset_index(drop=True)
    web = web.assign(quantity=1, total=web["rate"], outcome="delivered", is_demand=True)
    closing = np.where(rng.random(len(open_days)) < 0.05, 0, 9)
    delivered = [*DAYS[::100], pd.Timestamp("2025-04-08"), pd.Timestamp("2026-09-29")]
    return {
        "pos_lines": till,
        "online_lines": web,
        "stock": open_days[["date", "sku"]].assign(closing=closing, count_ok=True),
        "purchases": pd.DataFrame(
            {"received": np.repeat(delivered, 3), "sku": skus * 10, "quantity": 50,
             "unit_cost": rng.integers(500, 600, 30)}
        ),
        "items": pd.DataFrame({"sku": skus, "category": ["mice", "ram", "fans"],
                               "date_added": pd.Timestamp("2024-01-01")}),
        "competitor_prices": grid[["date", "sku"]].assign(
            competitor="A", price=rng.integers(900, 1100, len(grid)).astype(float)
        ),
    }  # fmt: skip


def table_of(shop: dict[str, pd.DataFrame]) -> pd.DataFrame:
    daily = build_sku_day(shop["pos_lines"], shop["online_lines"], shop["stock"],
                          shop["purchases"], shop["items"], DAYS, CLOSED, MISSING)  # fmt: skip
    return build_features(daily, shop["competitor_prices"], shop["items"], CALENDAR, CONFIG)


def change_after(shop: dict[str, pd.DataFrame], day: pd.Timestamp) -> dict[str, pd.DataFrame]:
    """Another future: sales deleted, changed and added, with other prices, stock and costs."""
    shop = {name: table.copy() for name, table in shop.items()}
    rng = np.random.default_rng(7)
    for name, money in (("pos_lines", "amount"), ("online_lines", "total")):
        table = shop[name]
        later = table["date"] > day
        table = table[~later | (rng.random(len(table)) < 0.5)].copy()
        later = table["date"] > day
        table.loc[later, "rate"] *= 3
        table.loc[later, "quantity"] *= 4
        table.loc[later, money] *= 12
        new = table.iloc[[0]].drop(columns=["date"]).merge(
            pd.DataFrame({"date": DAYS[(DAYS > day) & ~DAYS.isin(CLOSED)]}), how="cross"
        )  # fmt: skip
        shop[name] = pd.concat([table, new], ignore_index=True)
    stock, bought, rivals = shop["stock"], shop["purchases"], shop["competitor_prices"]
    stock.loc[stock["date"] > day, "closing"] = 0
    bought.loc[bought["received"] > day, "unit_cost"] *= 2
    rivals.loc[rivals["date"] > day, "price"] *= 2
    return shop


def shops():
    yield pytest.param(small_shop, id="small shop")
    yield pytest.param(
        lambda: {p.stem: pd.read_parquet(p) for p in REAL},
        id="cleaned dataset",
        marks=pytest.mark.skipif(not all(p.is_file() for p in REAL), reason="no clean data here"),
    )


@pytest.fixture(scope="module", params=shops())
def before(request):
    shop = request.param()
    return shop, table_of(shop)


@pytest.mark.parametrize("day", ["2025-04-07", "2025-08-14", "2026-09-28"])
def test_gate_the_future_does_not_change_any_feature(before, day):
    """14 Aug is in the middle of a week: weeks that started earlier must not change either."""
    shop, old = before
    day = pd.Timestamp(day)
    new = table_of(change_after(shop, day))
    known = old["week_start"] <= day + pd.Timedelta(days=1)
    columns = ["sku", "week_start", *FEATURES]
    pd.testing.assert_frame_equal(old.loc[known, columns], new.loc[known, columns])
    # The change is real, and this test would catch a price from inside the week.
    week = old["week_start"].between(day - pd.Timedelta(days=6), day + pd.Timedelta(days=1))
    for name in ("units", "price_elasticity", "price_carry_forward"):
        assert not old.loc[week, name].equals(new.loc[week, name]), name


def test_training_rows_never_use_prices_from_the_test_period(before):
    shop, old = before
    first_test_day = old.loc[old["is_test"], "week_start"].min()
    assert first_test_day == pd.Timestamp("2026-09-29")
    new = table_of(change_after(shop, first_test_day - pd.Timedelta(days=1)))
    train = ~old["is_test"]
    columns = [*KEYS, *OUTCOMES, *FEATURES]
    pd.testing.assert_frame_equal(old.loc[train, columns], new.loc[train, columns])


def test_elasticity_prices_and_outcomes_are_not_features():
    assert not set(FEATURES) & set(OUTCOMES)
    assert not {"price_seen", "days_since_price_seen", "closing_stock", "delivered_units"} & set(
        FEATURES
    )


def quiet_product(sales: dict[str, float]) -> pd.DataFrame:
    """SKU-day rows of one product that sells one unit on the given days, at the given prices."""
    daily = pd.DataFrame({"date": DAYS, "sku": "a", "status": "open", "units": 0.0})
    price = daily["date"].map({pd.Timestamp(d): p for d, p in sales.items()})
    return daily.assign(
        units=price.notna().astype(float), units_counter=0.0, units_online=0.0, unit_cost=500.0,
        price=price.ffill(), price_seen=price.notna(), stock_count_ok=True,
        ran_out_during_day=False, no_stock_all_day=False, pos_export_missing=False,
    )  # fmt: skip


def features_of(daily: pd.DataFrame, rivals: pd.DataFrame | None = None) -> pd.DataFrame:
    if rivals is None:
        rivals = pd.DataFrame({"date": DAYS, "sku": "a", "competitor": "A", "price": 100.0})
    items = pd.DataFrame({"sku": ["a"], "category": "mice", "date_added": DAYS[0]})
    return build_features(daily, rivals, items, CALENDAR, CONFIG).set_index("week_start")


def test_elasticity_price_is_the_midpoint_between_sales():
    table = features_of(quiet_product({"2025-01-08": 100, "2025-01-29": 400, "2026-11-10": 900}))
    middle, carried = table["price_elasticity"], table["price_carry_forward"]
    assert np.isnan(middle["2024-12-31"])  # before the first sale
    assert middle["2025-01-07"] == pytest.approx(100)
    assert middle["2025-01-14"] == pytest.approx(200)  # midpoint of the logs of 100 and 400
    assert carried["2025-01-14"] == pytest.approx(100)
    assert middle["2026-09-22"] == pytest.approx(400)  # the next sale is in the test period
    assert middle["2026-09-29"] == pytest.approx(600)
    # The forecast only knows the price of the last sale before the week.
    assert np.isnan(table["price"]["2025-01-07"])
    assert table["price"]["2025-01-14"] == 100 and table["price"]["2025-01-28"] == 100
    assert table["price"]["2025-02-04"] == 400


def test_lags_and_averages_read_the_right_weeks():
    """1 unit a day in the first week, 2 in the second, and so on."""
    daily = quiet_product({})
    number = (daily["date"] - pd.Timestamp("2024-12-03")).dt.days // 7
    table = features_of(daily.assign(units=number + 1.0))
    week = table.iloc[20]  # the 21st week: the last one had 20 units a day
    assert week["units"] == 21 * 7
    assert week[["units_lag_1w", "units_lag_2w", "units_lag_4w"]].tolist() == [140, 133, 119]
    assert week["units_mean_4w"] == pytest.approx(7 * 18.5)  # 17 to 20
    assert week["units_mean_13w"] == pytest.approx(7 * 14)  # 8 to 20


def test_price_against_its_own_past():
    table = features_of(quiet_product({"2025-01-08": 100, "2025-03-20": 200}))
    week = table.loc["2025-03-25"]  # the forecast day is 24 March
    assert week["price"] == 200 and week["price_vs_normal"] == 2
    assert week["days_since_price_change"] == 4
    assert table.loc["2025-03-18", "price_vs_normal"] == 1


def test_unavailable_days_are_missing_and_not_zero():
    daily = quiet_product({}).assign(units=1.0)
    day = daily["date"]
    ran_out = day == "2025-01-07"
    empty = day.between("2025-01-08", "2025-01-10")
    doubtful = day == "2025-01-11"
    daily.loc[ran_out | empty, "status"] = "stockout"
    daily.loc[ran_out, "ran_out_during_day"] = True
    daily.loc[empty, ["no_stock_all_day", "units"]] = [True, 0]
    daily.loc[doubtful, "stock_count_ok"] = False
    assert is_available(daily)[ran_out].all() and not is_available(daily)[empty | doubtful].any()
    table = features_of(daily)
    week = table.loc["2025-01-07"]
    assert (week["available_days"], week["units"], week["usable"]) == (3, 3, False)
    following = table.loc["2025-01-14"]
    assert np.isnan(following["units_lag_1w"]) and following["units_lag_2w"] == 7
    assert following["units_mean_4w"] == pytest.approx(7)


def test_competitor_price_expires_after_seven_days():
    # Weeks start on Tuesday, so the forecast days are Mondays 6, 13 and 20 January.
    rivals = pd.DataFrame({"date": pd.to_datetime(["2025-01-06"]), "sku": "a", "competitor": "A",
                           "price": 200.0})  # fmt: skip
    table = features_of(quiet_product({"2024-12-05": 100}), rivals)
    assert table["price_vs_median"]["2025-01-07"] == 0.5
    assert table["n_stores"]["2025-01-14"] == 1
    assert table["n_stores"]["2025-01-21"] == 0 and np.isnan(table["price_vs_median"]["2025-01-21"])


def test_calendar():
    table = features_of(quiet_product({}))
    assert len(table) == 104 and table.index[-1] == pd.Timestamp("2026-11-24")
    eid = table.loc["2025-04-01"]  # Eid was on Monday 31 March
    assert (eid["days_since_eid"], eid["planned_open_days"]) == (1, 5)
    assert table.loc["2025-03-25", "days_to_eid"] == 6
    assert table.loc["2025-08-12", ["is_sale_week", "is_aug_sep"]].all()
    assert table.loc["2025-08-12", "sale_days"] == 3
    ordinary = table.loc["2025-05-06"]
    assert not ordinary["is_sale_week"] and not ordinary["is_aug_sep"]
    assert not ordinary["is_wedding_season"] and ordinary["ramadan_days"] == 0
    assert (ordinary["month"], ordinary["salary_days"], ordinary["planned_open_days"]) == (5, 2, 7)
