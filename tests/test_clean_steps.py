"""Each cleaning step on small hand-made cases."""

import numpy as np
import pandas as pd
import pytest

from pricing.clean import read, steps
from pricing.clean.daily import build_sku_day, missing_export_days
from pricing.clean.items import match_items, match_name, pack_sizes
from pricing.clean.log import CleaningLog
from pricing.config import load_config

CONFIG = load_config("clean")
OLD = "Bill No,Date,Time,Item Code,Item Name,Qty,Rate,Disc,Amount,Payment,Salesman"
NEW = (
    "InvoiceNo,InvoiceDateTime,Barcode,Description,Quantity,UnitPrice,DiscPct,NetTotal,PayMode,User"
)
ITEMS = pd.DataFrame(
    {
        "sku": ["01350", "05120", "05270", "02700"],
        "barcode": ["2001103699977", "2005855458547", "2005539381543", "2005539399999"],
        "name": [
            "Steelseries QcK Cloth Mousepad",
            "SanDisk 256GB Ultra Dual Drive",
            "SanDisk 256GB Ultra Dual Drive Go",
            "ATK Dragonfly A9 Plus 2.0 Mouse",
        ],
        "category": ["mouse_pads", "usb_drives", "usb_drives", "mice"],
    }
)


def till(tmp_path, files: dict[str, tuple[str, list[str]]], encoding="utf-8") -> pd.DataFrame:
    for month, (header, lines) in files.items():
        width = header.count(",")
        text = [f"Shop – City{',' * width}", "," * width, header, *lines]
        (tmp_path / f"SalesReport_{month}.csv").write_bytes("\r\n".join(text).encode(encoding))
    return read.read_pos(tmp_path)


def old_line(bill="1", date="05/01/2025", time="12:00", code="01350", name="x", qty="1",
             rate="100", disc="0", amount="100", pay="CASH") -> str:  # fmt: skip
    return f"{bill},{date},{time},{code},{name},{qty},{rate},{disc},{amount},{pay},S1"


@pytest.mark.parametrize("encoding", ["utf-8", "cp1252"])
def test_both_layouts_and_encodings_give_one_table(tmp_path, encoding):
    files = {
        "Jan-2025": (OLD, [old_line(rate="Rs. 100"), ",,,,Sub Total,1,,,100,,",
                           "Page 1 of 1,,,,,,,,,,"]),
        "Mar-2026": (NEW, ["INV-00001,05-Mar-26 13:46,2001103699977,x,2,1250/-,2.00,2450,CASH,S1"]),
    }  # fmt: skip
    log = CleaningLog()
    pos = steps.parse_types(steps.remove_junk(till(tmp_path, files, encoding), log), log)
    assert pos["when"].tolist() == [pd.Timestamp("2025-01-05 12:00"),
                                    pd.Timestamp("2026-03-05 13:46")]  # fmt: skip
    assert pos["rate"].tolist() == [100, 1250]
    assert pos["line"].tolist() == [4, 4]


def test_money_styles():
    text = pd.Series(["Rs. 1,250", "1250/-", "1,250.00", "1250", ""])
    values = steps.parse_money(text)
    assert values[:4].eq(1250).all() and np.isnan(values[4])


def test_unreadable_date_is_an_error_not_a_dropped_row(tmp_path):
    pos = till(tmp_path, {"Jan-2025": (OLD, [old_line(date="2025-01-05")])})
    with pytest.raises(ValueError):
        steps.parse_types(steps.remove_junk(pos, CleaningLog()), CleaningLog())


@pytest.mark.parametrize(("first", "second", "kept"), [(2, 2, 2), (1, 2, 2), (1, 1, 1), (0, 2, 2)])
def test_duplicates_keep_the_largest_count_of_any_file(tmp_path, first, second, kept):
    line = old_line(date="01/02/2025")
    other = old_line(bill="9", date="31/01/2025")
    files = {"Jan-2025": (OLD, [other] + [line] * first), "Feb-2025": (OLD, [line] * second)}
    pos = steps.remove_junk(till(tmp_path, files), CleaningLog())
    result = steps.remove_repeats(pos, CleaningLog())
    same = result[result["bill_no"] == "1"]
    assert len(same) == kept
    assert set(same["file"]) == {"SalesReport_Feb-2025.csv"}
    assert (result["bill_no"] == "9").sum() == 1


def test_void_goes_and_its_corrected_copy_stays(tmp_path):
    lines = [old_line(pay="VOID"), old_line(bill="1-A"), old_line(bill="0", name="TEST")]
    log = CleaningLog()
    pos = steps.remove_junk(till(tmp_path, {"Jan-2025": (OLD, lines)}), log)
    assert steps.remove_tests_and_voids(pos, log)["bill_no"].tolist() == ["1-A"]


def test_power_cut_bills_skip_closed_days():
    when = pd.to_datetime(["2025-04-03 10:20", "2025-04-03 11:00", "2025-04-10 10:05"])
    pos = pd.DataFrame({"when": when, "file": "f", "line": [1, 2, 3]})
    closed = pd.DatetimeIndex(["2025-03-31", "2025-04-01", "2025-04-02"])
    log = CleaningLog()
    result = steps.move_power_cut_bills(pos, 11, closed, log)
    assert result["date"].dt.strftime("%m-%d").tolist() == ["03-30", "04-03", "04-09"]
    assert result["time_known"].tolist() == [False, True, False]
    assert log.corrections()["old"].tolist() == ["2025-04-03 10:20:00", "2025-04-10 10:05:00"]


def numbers(**columns) -> pd.DataFrame:
    size = max(len(v) for v in columns.values() if isinstance(v, list))
    base = {"kind": "sale", "bill_no": "1", "sku": "a", "file": "f", "line": range(size),
            "quantity": 1.0, "rate": 100.0, "discount": 0.0, "discount_percent": np.nan,
            "amount": 100.0, "when": pd.date_range("2025-01-01", periods=size)}  # fmt: skip
    return pd.DataFrame(base | columns, index=range(size))


def test_wrong_amount_is_recalculated_and_percentages_become_rupees():
    pos = numbers(amount=[150.0, 23000.0], rate=[100.0, 23520.0], discount=[0.0, np.nan],
                  discount_percent=[np.nan, 2.21])  # fmt: skip
    log = CleaningLog()
    result = steps.fix_amounts(pos, 1, log)
    assert result["amount"].tolist() == [100, 23000]
    assert result["discount"].tolist() == [0, 520]
    assert len(log.corrections()) == 1


def test_rate_typo_uses_nearby_dates_because_ram_prices_doubled():
    """A slow rise from 1,000 to 9,000 is real; a sudden 10 times is not."""
    rates = np.linspace(1000, 9000, 40).round()
    typed = rates.copy()
    typed[5] *= 10
    typed[35] /= 10
    pos = numbers(rate=typed.tolist(), amount=typed.tolist())
    online = pd.DataFrame({"sku": [], "when": pd.to_datetime([]), "rate": []})
    log = CleaningLog()
    result = steps.fix_typos(pos, online, CONFIG["typos"], log)
    assert np.allclose(result["rate"], rates)
    assert np.allclose(result["amount"], rates)
    fixed = log.corrections().query("field == 'rate'")
    assert fixed["line"].tolist() == [5, 35]
    assert float(fixed["old"].iloc[0]) == typed[5] and float(fixed["new"].iloc[0]) == rates[5]


def test_rate_is_left_alone_without_nearby_sales():
    when = pd.to_datetime(["2025-01-01", "2025-06-01", "2025-12-01"])
    pos = numbers(rate=[1000.0, 10000.0, 1000.0], when=when)
    online = pd.DataFrame({"sku": [], "when": pd.to_datetime([]), "rate": []})
    result = steps.fix_typos(pos, online, CONFIG["typos"], CleaningLog())
    assert result["rate"].tolist() == [1000, 10000, 1000]


def test_quantity_typo():
    pos = numbers(quantity=[1.0, 2.0, 10.0], amount=[100.0, 200.0, 1000.0])
    online = pd.DataFrame({"sku": [], "when": pd.to_datetime([]), "rate": []})
    result = steps.fix_typos(pos, online, CONFIG["typos"], CleaningLog())
    assert result["quantity"].tolist() == [1, 2, 1]
    assert result["amount"].tolist() == [100, 200, 100]


def test_bill_discount_is_shared_and_no_rupee_is_lost():
    pos = numbers(kind=["sale", "sale", "sale", "bill_discount", "sale"],
                  bill_no=["1", "1", "1", "1", "2"], quantity=[1.0, 1.0, 1.0, np.nan, 1.0],
                  rate=[100.0, 100.0, 100.0, np.nan, 100.0],
                  discount=[0.0, 0.0, 0.0, np.nan, 0.0],
                  amount=[100.0, 100.0, 100.0, -50.0, 100.0])  # fmt: skip
    result = steps.spread_bill_discounts(pos, CleaningLog())
    assert result["amount"].tolist() == [83, 83, 84, 100]
    assert (result["rate"] - result["discount"] == result["amount"]).all()


def test_item_matching_by_code_then_name():
    lines = pd.DataFrame(
        [
            ("1350", "whatever"),
            ("2005855458547", "x"),
            ("", "steelseries qck cloth mousepad"),
            ("2.00554E+12", "ATK Dragonfly A9 Plus 2.0 Muose"),
            ("2.00554E+12", "Steelseries QcK Cloth Mousepad"),  # code and name disagree
            ("", "MISC ITEM"),
            ("", "ultra drive"),
        ],
        columns=["code", "name"],
    )
    found = match_items(lines, ITEMS, CONFIG["items"])["sku"]
    assert found[:4].tolist() == ["01350", "05120", "01350", "02700"]
    assert found[4:].isna().all()


@pytest.mark.parametrize(
    ("title", "sku"),
    [
        ("SanDisk 256GB Ultra Dual Drive Go USB Type-C Flash Drive, Black", "05270"),
        ("SanDisk 256GB Ultra Dual Drive Luxe USB Type-C Flash Drive", "05120"),
        ("Sandisk Dual", None),
    ],
)
def test_the_more_specific_name_wins(title, sku):
    names = {s: [n] for s, n in zip(ITEMS["sku"], ITEMS["name"], strict=True)}
    assert match_name(title, names, CONFIG["items"])["sku"] == sku


def test_pack_sizes():
    assert pack_sizes("Fan Black – 3 Pack (Pack of 2)") == {2, 3}
    assert pack_sizes("RAM 32GB (1x32GB)") == set()


def online_order(created: str, status: str, customer="C1", number=1) -> dict:
    return {"order_id": f"W{number}", "created_at": created, "customer": customer,
            "title": "Steelseries QcK Cloth Gaming Mousepad - Small", "quantity": "1",
            "rate": "100", "discount": "0", "total": "100", "payment": "COD", "status": status,
            "status_updated_at": "", "line": number + 1}  # fmt: skip


def test_online_uses_pakistan_time_and_keeps_refused_orders_as_demand():
    orders = pd.DataFrame(
        [
            online_order("2025-01-01T18:59:59Z", "Refused", number=1),
            online_order("2025-01-01T19:00:00Z", "Cancelled", customer="C2", number=2),
            online_order("2025-01-01T20:00:00Z", "Delivered", customer="C2", number=3),
        ]
    )
    result = steps.clean_online(orders, ITEMS, CONFIG, CleaningLog())
    assert result["date"].dt.day.tolist() == [1, 2, 2]
    assert result["is_demand"].tolist() == [True, False, True]  # C2 ordered again an hour later
    assert result["sku"].eq("01350").all()


def test_stock_counts_are_doubtful_until_the_stock_take():
    stock = pd.DataFrame(
        {"date": pd.date_range("2025-01-01", periods=6), "sku": "a",
         "closing": [5, 0, -2, 1, 4, 3], "stock_take": [False, False, False, False, True, False]}
    )  # fmt: skip
    result = steps.check_stock(stock, CleaningLog())
    assert result["count_ok"].tolist() == [True, True, False, False, True, True]


def test_impossible_purchases_are_removed_and_logged():
    day = pd.Timestamp("2025-01-05")
    good = {"ordered": day, "received": day, "sku": "01350", "quantity": 2, "unit_cost": 5,
            "total_cost": 10}  # fmt: skip
    table = pd.DataFrame([good, good | {"total_cost": 11}, good | {"sku": "99999"}])
    log = CleaningLog()
    assert len(steps.check_purchases(table, ITEMS, log)) == 1
    assert log.step_table()["removed"].tolist() == [2]


def test_uncertain_competitor_titles_are_reported():
    prices = pd.DataFrame({"date": pd.Timestamp("2025-01-01"), "competitor": ["A", "B"],
                           "title": ["Sandisk Dual", "ATK Dragonfly A9 Plus 2.0 Mouse"],
                           "price": [1, 2], "file": "f", "line": [2, 3]})  # fmt: skip
    names = {s: [n] for s, n in zip(ITEMS["sku"], ITEMS["name"], strict=True)}
    log = CleaningLog()
    assert steps.clean_competitors(prices, names, CONFIG["items"], log)["sku"].tolist() == ["02700"]
    assert log.titles[0][["name", "rows"]].values.tolist() == [["Sandisk Dual", 1]]


def test_sku_day_statuses_and_stock_flags():
    days = pd.date_range("2025-01-01", periods=8)
    closed, missing = days[[2]], days[[6]]
    pos = pd.DataFrame({"date": days[[0, 1, 5]], "sku": "01350", "quantity": [2.0, 1.0, -1.0],
                        "rate": [100.0, 110.0, 100.0], "amount": [200.0, 110.0, -100.0],
                        "kind": ["sale", "sale", "return"]})  # fmt: skip
    online = pd.DataFrame({"date": days[[6]], "sku": "01350", "quantity": 1, "rate": 120,
                           "total": 120, "outcome": "delivered", "is_demand": True})  # fmt: skip
    stock = pd.DataFrame({"date": days.delete(2), "sku": "01350",
                          "closing": [1, 0, 0, 0, 1, 3, -1],
                          "count_ok": [True] * 6 + [False]})  # fmt: skip
    purchases = pd.DataFrame({"received": days[[4]], "sku": "01350", "quantity": 1,
                              "unit_cost": 60})  # fmt: skip
    table = build_sku_day(pos, online, stock, purchases, ITEMS.iloc[:1], days, closed, missing)
    assert table["status"].tolist() == [
        "open", "stockout", "closed", "stockout", "stockout", "open", "missing_export", "open",
    ]  # fmt: skip
    assert table.index[table["ran_out_during_day"]].tolist() == [1, 4]  # day 4 had a delivery
    assert table.index[table["no_stock_all_day"]].tolist() == [3]  # the last count was day 1
    assert table["units"].isna().tolist() == [False, False, True, False, False, False, True, False]
    assert table.loc[6, "units_online"] == 1 and table.loc[6, "revenue_online"] == 120
    unknown = ["units", "revenue", "revenue_counter", "units_returned_counter"]
    assert table.loc[6, unknown].isna().all()
    assert table.loc[5, "units"] == 0 and table.loc[5, "units_returned_counter"] == 1
    assert table["price"].tolist() == [100, 110, 110, 110, 110, 110, 120, 120]
    assert table["unit_cost"].isna().tolist() == [True] * 4 + [False] * 4


def test_price_before_the_first_sale_stays_empty():
    days = pd.date_range("2025-01-01", periods=2)
    pos = pd.DataFrame({"date": days[[1]], "sku": "01350", "quantity": 1.0, "rate": 100.0,
                        "amount": 100.0, "kind": "sale"})  # fmt: skip
    online = pd.DataFrame(columns=["date", "sku", "quantity", "rate", "total", "outcome",
                                   "is_demand"]).astype({"is_demand": bool})  # fmt: skip
    online["date"] = pd.to_datetime(online["date"])
    stock = pd.DataFrame({"date": days, "sku": "01350", "closing": 5, "count_ok": True})
    purchases = pd.DataFrame({"received": days[:0], "sku": [], "quantity": [], "unit_cost": []})
    none = pd.DatetimeIndex([])
    table = build_sku_day(pos, online, stock, purchases, ITEMS.iloc[:1], days, none, none)
    assert np.isnan(table["price"][0]) and table["price"][1] == 100


def test_a_day_without_till_lines_is_missing_unless_the_shop_was_closed():
    days = pd.date_range("2025-01-01", periods=4)
    pos = pd.DataFrame({"when": days[[0]] + pd.Timedelta(hours=12)})
    assert list(missing_export_days(pos, days, days[[1]])) == list(days[[2, 3]])
