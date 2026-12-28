import pytest

from pricing.config import load_config
from pricing.evaluate.realism import choose_level, compare
from pricing.simulate.run import simulate


def bands(*counts):
    return {str(i): {"skus": n} for i, n in enumerate(counts)}


def test_level_follows_the_rule_fixed_before_simulating():
    rule = load_config("calibrate")["realism"]
    assert choose_level(bands(191, 93), bands(10, 10), rule) == ("sku_day", ["0", "1"])
    # Only 10 of 40 simulated products are in a band with enough real ones.
    assert choose_level(bands(191, 15), bands(10, 30), rule) == ("category_day", ["0"])
    assert choose_level(bands(191, 93), bands(4, 36), rule) == ("sku_day", ["1"])


@pytest.fixture(scope="module")
def table():
    world, shop = simulate(42)
    return compare(shop.ledger, world.days, world.sale_day)


def test_both_groups_are_reported(table):
    assert set(table["group"]) == {"fitted", "held_out"}
    real = load_config("calibration")
    for row in table.itertuples():
        assert real[row.statistic]["group"] == row.group


def test_every_mismatch_is_explained(table):
    unexplained = table[(table["verdict"] == "mismatch") & (table["note"] == "")]
    assert unexplained.empty, unexplained[["statistic", "part"]]


def test_refusal_gap_and_payment_mix_are_stated(table):
    gap = table[table["statistic"] == "refunded_or_returned_rate_cod"]
    assert (gap["verdict"] == "mismatch").all()
    assert gap["note"].str.contains("interview").all()
    payment = table[table["statistic"] == "payment_mix"]
    assert payment["verdict"].tolist() == ["not compared"]
