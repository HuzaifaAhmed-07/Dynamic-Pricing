"""Elasticity estimates on made-up shops where the right answer is known."""

import numpy as np
import pandas as pd
import pytest

from pricing.config import load_config
from pricing.models import elasticity as el

RULES = load_config("models")["elasticity"]


def shop(slope: float = -3.0, trap: bool = False, seed: int = 0, level: float = 20.0):
    """Eight products of one category over 90 weeks. The trap: dearer before Eid, in high demand."""
    rng = np.random.default_rng(seed)
    parts = []
    for number in range(8):
        weeks = pd.date_range("2025-01-07", periods=90, freq="7D")
        before = np.zeros(90)
        before[[10, 11, 20, 21, 60, 61, 70, 71]] = 1
        log_price = rng.normal(0, 0.05, 90) + (0.15 * before if trap else 0)
        competitor = rng.normal(0, 0.05, 90)
        demand = level * np.exp(slope * log_price + 0.8 * competitor + 1.2 * before)
        price = 1000 * (number + 1) * np.exp(log_price)
        parts.append(
            pd.DataFrame(
                {
                    "sku": f"s{number}", "category": "mice", "week_start": weeks,
                    "units": rng.poisson(demand).astype(float), "available_days": 7,
                    "price_elasticity": price, "price_carry_forward": price,
                    "log_competitor": competitor, "before_eid": before, "after_eid": 0.0,
                    "sale_days": 0, "is_aug_sep": False,
                }
            )
        )  # fmt: skip
    return pd.concat(parts, ignore_index=True)


def test_known_elasticity_is_recovered():
    found = el.fit_category(shop(), "price_elasticity", RULES["controls"])
    assert found["estimate"] == pytest.approx(-3.0, abs=0.25)
    assert found["freedom"] == 7


def test_pre_eid_trap_fools_only_the_naive_version():
    rows = shop(trap=True)
    naive = el.fit_category(rows, "price_elasticity", [])["estimate"]
    controlled = el.fit_category(rows, "price_elasticity", RULES["controls"])["estimate"]
    assert naive > -1.0
    assert controlled == pytest.approx(-3.0, abs=0.3)


def test_fewer_available_days_are_not_read_as_low_demand():
    rows = shop()
    dear = rows["price_elasticity"] > rows.groupby("sku")["price_elasticity"].transform("median")
    rows["available_days"] = np.where(dear, 4, 7)
    rng = np.random.default_rng(1)
    rows["units"] = rng.binomial(rows["units"].astype(int), rows["available_days"] / 7)
    found = el.fit_category(rows, "price_elasticity", RULES["controls"])["estimate"]
    assert found == pytest.approx(-3.0, abs=0.35)


def test_shrinking_moves_noisy_estimates_more():
    raw, error = np.array([-1.0, -3.0, -5.0, -7.0]), np.array([0.2, 0.2, 0.2, 2.0])
    new, new_error, mean, spread = el.shrink(raw, error)
    moved = np.abs(new - raw)
    assert moved[3] == moved.max()
    assert (np.abs(new - mean) <= np.abs(raw - mean)).all()
    assert spread > 0
    assert new_error[3] < error[3]


def test_shrinking_equal_groups_gives_the_common_mean():
    new, _, mean, spread = el.shrink(np.array([-3.0, -3.1, -2.9]), np.array([1.0, 1.0, 1.0]))
    assert spread == 0
    assert new == pytest.approx([mean] * 3)


def test_versions_and_products_all_have_intervals():
    rows = pd.concat(
        [shop(slope, seed=i).assign(category=c, sku=lambda t, c=c: c + t["sku"])
         for i, (c, slope) in enumerate({"mice": -3.4, "fans": -2.2, "pads": -2.8}.items())],
        ignore_index=True,
    )  # fmt: skip
    table = el.category_estimates(rows, RULES)
    assert len(table) == 9
    assert (table["low"] < table["estimate"]).all()
    assert (table["estimate"] < table["high"]).all()
    changes = pd.Series(5, index=rows["sku"].unique())
    skus = el.sku_estimates(rows, table, changes, RULES)
    assert len(skus) == 24
    assert skus[["estimate", "low", "high"]].notna().all().all()


def test_only_seen_price_changes_are_counted():
    daily = pd.DataFrame(
        {"sku": ["a"] * 6 + ["b"], "date": [*pd.date_range("2026-01-01", periods=6)]
         + [pd.Timestamp("2026-01-01")],
         "price": [100.0, 105.0, 110.0, 110.0, 120.0, 130.0, 50.0],
         "price_seen": [True, False, True, True, True, True, True]}
    )  # fmt: skip
    # 105 was not seen, and 130 comes after the last day.
    found = el.count_price_changes(daily, pd.Timestamp("2026-01-05"))
    assert found.to_dict() == {"a": 2, "b": 0}


def test_table_leaves_out_ram_the_final_weeks_and_unknown_prices():
    rows = shop()
    rows["price"], rows["price_vs_median"], rows["is_test"] = rows["price_elasticity"], 1.0, False
    rows["usable"], rows["days_to_eid"], rows["days_since_eid"] = True, 60, 60
    rows.loc[rows["sku"] == "s0", "category"] = "ram"
    rows.loc[rows["sku"] == "s1", "is_test"] = True
    rows.loc[rows["sku"] == "s2", "price_vs_median"] = np.nan
    rows.loc[rows["sku"] == "s3", "usable"] = False
    found = el.elasticity_table(rows, RULES, ["ram"])
    assert set(found["sku"]) == {"s4", "s5", "s6", "s7"}


def test_eid_weeks():
    """Eid is on day `ahead` of the week; the shares count the days of the week around it."""
    rows = shop().head(4)
    rows["price"], rows["price_vs_median"] = 1.0, 1.0
    rows["is_test"], rows["usable"] = False, True
    rows["days_to_eid"] = [3, 14, 20, 60]
    rows["days_since_eid"] = [60, 60, 60, 4]
    found = el.elasticity_table(rows, RULES, [])
    assert (found["before_eid"] * 7).round().tolist() == [3, 7, 1, 0]
    assert (found["after_eid"] * 7).round().tolist() == [3, 0, 0, 4]


def test_the_main_version_is_the_midpoint_price():
    assert RULES["main_version"] == "controlled_midpoint"
    assert RULES["versions"]["controlled_midpoint"] == {
        "price": "price_elasticity",
        "controls": True,
    }
