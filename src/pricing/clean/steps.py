"""Small cleaning steps. Each takes a table and the log, and returns a new table."""

import numpy as np
import pandas as pd

from pricing.clean.items import match_titles, pack_sizes
from pricing.clean.log import CleaningLog
from pricing.clean.read import POS_TEXT

LOCAL = "Asia/Karachi"


# --- Till exports -----------------------------------------------------------------------------


def remove_junk(pos: pd.DataFrame, log: CleaningLog) -> pd.DataFrame:
    """Banners, blank lines, subtotals and page numbers are print, not sales."""
    step = "junk rows"
    pos = log.drop(pos, pos["is_heading"], "pos", step, "banner, blank or column names")
    pos = log.drop(pos, pos[POS_TEXT].eq("").all(axis=1), "pos", step, "blank row")
    subtotal = pos["name"].eq("Sub Total") & pos["bill_no"].eq("")
    pos = log.drop(pos, subtotal, "pos", step, "daily subtotal")
    page = pos["bill_no"].str.fullmatch(r"Page \d+ of \d+")
    return log.drop(pos, page, "pos", step, "page number").drop(columns="is_heading")


def remove_repeats(pos: pd.DataFrame, log: CleaningLog) -> pd.DataFrame:
    """Lines that overlapping exports contain twice.

    Copies are counted per file and the largest count is kept: a line that stands twice in one
    file and twice in the other was really sold twice. The copy in the file of its own month stays.
    """
    copy = pos.groupby(["file", *POS_TEXT]).cumcount()
    own_file = "SalesReport_" + parse_when(pos).dt.strftime("%b-%Y") + ".csv"
    order = (pos["file"] != own_file).sort_values(kind="stable").index
    repeated = pos[POS_TEXT].assign(copy=copy).loc[order].duplicated().reindex(pos.index)
    return log.drop(pos, repeated, "pos", "duplicates", "same line in an overlapping export")


def parse_when(pos: pd.DataFrame) -> pd.Series:
    """Old till: 31/12/2025 and 18:30. New till: 31-Mar-26 18:30. Anything else is an error."""
    old = pos["time_text"] != ""
    text = pos["date_text"].where(~old, pos["date_text"] + " " + pos["time_text"])
    when = pd.Series(pd.NaT, index=pos.index, dtype="datetime64[ns]")
    when[old] = pd.to_datetime(text[old], format="%d/%m/%Y %H:%M")
    when[~old] = pd.to_datetime(text[~old], format="%d-%b-%y %H:%M")
    return when


def parse_money(text: pd.Series) -> pd.Series:
    """`Rs. 1,250`, `1250/-` and `1,250.00` all become 1250. An empty cell stays empty."""
    plain = text.str.replace(r"^Rs\.?\s*|/-$|,", "", regex=True).str.strip()
    return pd.to_numeric(plain.replace("", np.nan))


def parse_types(pos: pd.DataFrame, log: CleaningLog) -> pd.DataFrame:
    """Text to dates and numbers. An unreadable value stops the run instead of being skipped."""
    styled = pos["rate"].ne("") & ~pos["rate"].str.fullmatch(r"-?\d+(\.\d+)?")
    log.note("pos", "types", len(pos), "rate written as Rs. 1,250 or 1250/-", changed=styled.sum())
    numbers = {
        c: parse_money(pos[c])
        for c in ("quantity", "rate", "discount", "discount_percent", "amount")
    }
    return pos.assign(when=parse_when(pos), **numbers).drop(columns=["date_text", "time_text"])


def remove_tests_and_voids(pos: pd.DataFrame, log: CleaningLog) -> pd.DataFrame:
    """A void is always followed by a corrected copy, which stays."""
    test = pos["name"].str.strip().str.upper().eq("TEST")
    pos = log.drop(pos, test, "pos", "voids and tests", "test bill")
    return log.drop(pos, pos["payment"].eq("VOID"), "pos", "voids and tests", "voided bill")


def move_power_cut_bills(
    pos: pd.DataFrame, opening_hour: int, closed: pd.DatetimeIndex, log: CleaningLog
) -> pd.DataFrame:
    """Bills stamped before opening were typed in later: they belong to the previous open day.

    The real time is lost, so `time_known` is False and the time is set to midnight.
    """
    late = pos["when"].dt.hour < opening_hour
    day = pos["when"].dt.normalize()
    before = day - pd.Timedelta(days=1)
    while before.isin(closed).any():
        before = before.where(~before.isin(closed), before - pd.Timedelta(days=1))
    pos = log.correct(pos, late, "when", before, "power cuts", "typed in the next morning")
    return pos.assign(time_known=~late, date=pos["when"].dt.normalize())


def mark_returns(pos: pd.DataFrame, log: CleaningLog) -> pd.DataFrame:
    """Negative quantities are returns: they lower revenue, not demand."""
    back = pos["quantity"] < 0
    linked = back & pos["bill_no"].str.startswith("R-")
    log.note("pos", "returns", len(pos), "return linked to its bill", changed=linked.sum())
    log.note("pos", "returns", len(pos), "return without a bill", changed=(back & ~linked).sum())
    kind = np.select([back, pos["name"].eq("BILL DISCOUNT")], ["return", "bill_discount"], "sale")
    return pos.assign(kind=kind, returned_bill=pos["bill_no"].str[2:].where(linked))


def fix_amounts(pos: pd.DataFrame, tolerance: float, log: CleaningLog) -> pd.DataFrame:
    """Make amount = quantity x rate - discount, and turn percentages into rupees.

    The percentage has two decimals. If it agrees with the amount, the amount gives the exact
    discount.
    """
    gross = pos["quantity"] * pos["rate"]
    from_percent = gross * pos["discount_percent"] / 100
    rounding = tolerance + gross.abs() * 0.00005
    percent_fits = (gross - from_percent - pos["amount"]).abs() <= rounding
    discount = pos["discount"].fillna(
        (gross - pos["amount"]).where(percent_fits, from_percent.round())
    )
    pos = pos.assign(discount=discount)
    wrong = pos["kind"].ne("bill_discount") & ((gross - discount - pos["amount"]).abs() > tolerance)
    pos = log.correct(pos, wrong, "amount", gross - discount, "amounts",
                      "amount was not quantity x rate - discount")  # fmt: skip
    return pos.drop(columns="discount_percent")


def nearby_rate(lines: pd.DataFrame, limits: dict) -> pd.Series:
    """Median rate of the nearest other lines of the same product; empty without enough of them.

    `lines` needs sku, when and rate.
    """
    result = pd.Series(np.nan, index=lines.index)
    for _, part in lines.dropna(subset=["sku"]).groupby("sku"):
        days = part["when"].to_numpy().astype("datetime64[s]").astype(float) / 86400
        rates = part["rate"].to_numpy()
        for place, index in enumerate(part.index):
            distance = np.abs(days - days[place])
            distance[place] = np.inf
            nearest = np.argsort(distance, kind="stable")[: limits["nearest_lines"]]
            nearest = nearest[distance[nearest] <= limits["nearest_days"]]
            if len(nearest) >= limits["fewest_lines"]:
                result[index] = np.median(rates[nearest])
    return result


def fix_typos(
    pos: pd.DataFrame, online: pd.DataFrame, limits: dict, log: CleaningLog
) -> pd.DataFrame:
    """One zero too many or too few in a rate or a quantity."""
    items = pos["kind"] != "bill_discount"
    both = pd.concat(
        [pos.loc[items, ["sku", "when", "rate"]],
         online[["sku", "when", "rate"]].set_index("line_" + online.index.astype(str))]
    )  # fmt: skip
    usual = nearby_rate(both, limits).reindex(pos.index)
    unchecked = items & pos["sku"].notna() & usual.isna()
    log.note("pos", "typos", len(pos),
             f"rate not checked: too few nearby sales ({unchecked.sum()} lines)")  # fmt: skip
    low, high = limits["tenfold"]
    ratio = pos["rate"] / usual
    big, small = ratio.between(low, high), (1 / ratio).between(low, high)
    pos = log.correct(pos, big, "rate", pos["rate"] / 10, "typos", "rate has an extra zero")
    pos = log.correct(pos, small, "rate", pos["rate"] * 10, "typos", "rate misses a zero")

    tens = items & (pos["quantity"] >= 10) & (pos["quantity"] % 10 == 0)
    largest = pos[items & ~tens].groupby("sku")["quantity"].max()
    typo = tens & (pos["quantity"] > limits["quantity_jump"] * pos["sku"].map(largest))
    pos = log.correct(pos, typo, "quantity", pos["quantity"] / 10, "typos",
                      "quantity has an extra zero")  # fmt: skip
    amount = pos["quantity"] * pos["rate"] - pos["discount"]
    return log.correct(pos, big | small | typo, "amount", amount, "typos",
                       "amount follows the corrected typo")  # fmt: skip


def spread_bill_discounts(pos: pd.DataFrame, log: CleaningLog) -> pd.DataFrame:
    """Share a discount on the whole bill over its lines, in proportion to their value."""
    extra = pos["kind"] == "bill_discount"
    totals = -pos[extra].groupby("bill_no")["amount"].sum()
    lines = pos[~extra]
    gross = lines["quantity"] * lines["rate"]
    bill_gross = gross.groupby(lines["bill_no"]).transform("sum")
    homeless = set(totals.index) - set(lines["bill_no"])
    if homeless:
        raise ValueError(f"Bill discounts without a bill: {sorted(homeless)[:5]}")
    exact = (lines["bill_no"].map(totals).fillna(0) * gross / bill_gross).fillna(0)
    share = exact.round()
    # Rounding may leave a rupee over: the last line of the bill takes it.
    left = (exact - share).groupby(lines["bill_no"]).transform("sum").round()
    share += left.where(~lines["bill_no"].duplicated(keep="last"), 0)
    touched = lines["bill_no"].isin(totals.index)
    pos = pos.assign(
        discount=pos["discount"].add(share, fill_value=0),
        amount=pos["amount"].sub(share, fill_value=0),
    )
    log.note("pos", "bill discounts", len(pos), "received a share of a bill discount",
             changed=touched.sum())  # fmt: skip
    return log.drop(pos, extra, "pos", "bill discounts", "discount line, now shared over its bill")


# --- Other sources ----------------------------------------------------------------------------


def clean_online(
    online: pd.DataFrame, items: pd.DataFrame, config: dict, log: CleaningLog
) -> pd.DataFrame:
    """Local time, product and outcome of every online order line.

    `is_demand` is False only for a cancelled order that the same customer placed again: refused
    and cancelled orders were still wanted when they were placed.
    """
    size = len(online)
    copies = online.drop(columns="line").duplicated()
    online = log.drop(online, copies, "online", "duplicates", "same order line twice")
    utc = pd.to_datetime(online["created_at"], format="%Y-%m-%dT%H:%M:%SZ", utc=True)
    when = utc.dt.tz_convert(LOCAL).dt.tz_localize(None)
    moved = when.dt.date != utc.dt.date
    log.note("online", "time zone", size, "UTC to Pakistan time moved it to the next day",
             changed=moved.sum())  # fmt: skip
    outcome = online["status"].map(config["status"])
    if outcome.isna().any():
        raise ValueError(f"Unknown order status: {online['status'][outcome.isna()].unique()}")
    names = {s: [n] for s, n in zip(items["sku"], items["name"], strict=True)}
    found = match_titles(online["title"], names, config["items"])
    log.uncertain("online", online["title"], found)
    products = found["sku"].dropna().to_dict()
    known = [sku for sku in products.values() if sku]
    if len(known) != len(set(known)):
        raise ValueError("Two online titles were matched to the same product")
    online = online.assign(
        when=when,
        date=when.dt.normalize(),
        sku=online["title"].map(products),
        outcome=outcome,
        **{c: pd.to_numeric(online[c]) for c in ("quantity", "rate", "discount", "total")},
    )
    if not (online["quantity"] * online["rate"] - online["discount"]).eq(online["total"]).all():
        raise ValueError("An online total is not quantity x rate - discount")
    log.note("online", "item matching", len(online), "title matched to the item list",
             changed=online["sku"].notna().sum())  # fmt: skip

    later = online.sort_values("when").groupby(["customer", "title"])["when"].shift(-1)
    again = (later - online["when"]) <= pd.Timedelta(hours=config["online"]["repeat_order_hours"])
    mistake = again & online["outcome"].eq("cancelled")
    mistake |= online["title"].str.strip().str.upper().eq("TEST")
    log.note("online", "order status", len(online),
             "cancelled as a test or repeat, not counted as demand",
             changed=mistake.sum())  # fmt: skip
    for name in ("cancelled", "refused", "returned"):
        log.note("online", "order status", len(online), f"{name}: demand, but no revenue",
                 changed=(online["outcome"].eq(name) & ~mistake).sum())  # fmt: skip
    return online.assign(is_demand=~mistake).drop(columns=["created_at", "status_updated_at"])


def check_stock(stock: pd.DataFrame, log: CleaningLog) -> pd.DataFrame:
    """Mark counts that cannot be trusted: from a negative count until the next stock-take."""
    stock = stock.sort_values(["sku", "date"], ignore_index=True)
    period = stock.groupby("sku")["stock_take"].cumsum()
    negative = stock["closing"] < 0
    doubtful = negative.groupby([stock["sku"], period]).cummax()
    log.note("stock", "wrong counts", len(stock), "negative count, not trusted",
             changed=negative.sum())  # fmt: skip
    log.note("stock", "wrong counts", len(stock), "between a negative count and the stock-take",
             changed=(doubtful & ~negative).sum())  # fmt: skip
    return stock.assign(count_ok=~doubtful)


def check_purchases(purchases: pd.DataFrame, items: pd.DataFrame, log: CleaningLog) -> pd.DataFrame:
    """Deliveries need a known product, a total that adds up and dates in the right order."""
    good = (
        purchases["sku"].isin(items["sku"])
        & (purchases["quantity"] * purchases["unit_cost"]).eq(purchases["total_cost"])
        & (purchases["received"] >= purchases["ordered"])
    )
    return log.drop(purchases, ~good, "purchases", "checks",
                    "unknown product, wrong total or impossible date")  # fmt: skip


def clean_competitors(
    prices: pd.DataFrame, names: dict[str, list[str]], limits: dict, log: CleaningLog
) -> pd.DataFrame:
    """One price per day, competitor and product. Missing days stay missing."""
    found = match_titles(prices["title"], names, limits)
    products = found["sku"].dropna().to_dict()
    prices = prices.assign(sku=prices["title"].map(products))
    ours = {sku: set().union(*map(pack_sizes, titles)) for sku, titles in names.items()}
    odd = {t for t, sku in products.items() if sku and pack_sizes(t) - ours[sku]}
    step = "item matching"
    prices = log.drop(prices, prices["title"].isin(odd), "competitors", step,
                      "another pack size than ours")  # fmt: skip
    log.uncertain("competitors", prices["title"], found)
    prices = log.drop(prices, prices["sku"].isna(), "competitors", step, "uncertain title")
    keys = ["date", "competitor", "sku"]
    prices = log.drop(prices, prices.duplicated(keys), "competitors", "duplicates",
                      "second price of the same day")  # fmt: skip
    return prices[[*keys, "price", "file", "line"]]
