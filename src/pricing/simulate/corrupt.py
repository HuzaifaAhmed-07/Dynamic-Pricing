"""Add the mess of a real shop to clean exports, and log every injected error.

This step never changes what happened, only how it was written down.
"""

from dataclasses import dataclass, replace
from typing import Any

import numpy as np
import pandas as pd

from pricing.simulate.export import (
    NEW_TILL,
    POS_HEADERS,
    Exports,
    format_pos,
    pos_file_name,
)
from pricing.simulate.rng import stream

STOCK_FILE = "inventory/stock_register.xlsx"
LOG_COLUMNS = ["row_id", "file", "error_type", "original", "corrupted"]
CATEGORY_WORDS = {
    "mouse_pads": "pad", "mice": "mouse", "headsets": "headset", "keyboards": "keyboard",
    "usb_drives": "usb", "controllers": "controller", "fans": "fan", "ram": "ram",
}  # fmt: skip
SPELLINGS = {
    "attack shark": "ATACK SHARK", "redragon": "RED DRAGON", "steelseries": "STEEL SERIES",
    "logitech": "LOGITEC", "gamesir": "GAME SIR", "sandisk": "SAN DISK", "aula": "AULLA",
    "kingston": "KINGSTAN", "corsair": "CORSIAR", "adata": "A DATA", "lian li": "LIANLI",
}  # fmt: skip


@dataclass(frozen=True)
class Mess:
    """Corrupted tables, the finished POS files and the answer key of every error."""

    exports: Exports
    pos_files: dict[str, tuple[list[list[str]], str]]
    log: pd.DataFrame
    rates: pd.DataFrame


class Log:
    """Collects injected errors, and how many were planned."""

    def __init__(self) -> None:
        self.rows: list[tuple] = []
        self.planned: list[dict[str, Any]] = []

    def add(self, row_id: str, file: str, error: str, original: Any, corrupted: Any) -> None:
        self.rows.append((row_id, file, error, str(original), str(corrupted)))

    def plan(self, error: str, unit: str, base: int, configured: float, injected: int) -> None:
        """`configured` is a rate below 1, or a plain count."""
        wanted = configured * base if configured < 1 else configured
        self.planned.append(
            {
                "error_type": error,
                "unit": unit,
                "base": base,
                "configured": configured,
                "expected": round(wanted, 1),
                "injected": injected,
            }
        )


def name_variant(name: str, category: str, rng: np.random.Generator) -> str:
    """The same product, typed by someone in a hurry."""
    word = CATEGORY_WORDS[category]
    lower = name.lower()
    brand = next((b for b in SPELLINGS if lower.startswith(b)), None)
    options = [
        name.upper(),
        lower.replace("-", " "),
        f"{lower} {word}" if word not in lower else lower.replace(word, "").strip() + f" {word}",
    ]
    if brand:
        options.append(SPELLINGS[brand] + name[len(brand) :].upper())
        rest = lower[len(brand) :].strip()
        options.append(rest if word in rest else f"{rest} {word}")
    letters = [i for i in range(1, len(name) - 2) if name[i : i + 2].isalpha()]
    if letters:
        i = int(rng.choice(letters))
        options.append(name[:i] + name[i + 1] + name[i] + name[i + 2 :])
    options = [" ".join(o.split()) for o in options]
    options = [o for o in dict.fromkeys(options) if o != name]
    return options[int(rng.integers(len(options)))]


def price_style(rate: str, rng: np.random.Generator) -> str:
    value = int(rate)
    return [f"Rs. {value:,}", f"{value}/-", f"{value:,}.00"][int(rng.integers(3))]


def choose(rng: np.random.Generator, options, count: int) -> np.ndarray:
    """Exactly `count` different options, in their original order."""
    options = np.asarray(options)
    if count > len(options):
        raise ValueError(f"cannot choose {count} from {len(options)}")
    return options[np.sort(rng.choice(len(options), count, replace=False))]


def corrupt_bills(
    pos: pd.DataFrame, config: dict, days_open: pd.DatetimeIndex, log: Log, seed: int
) -> pd.DataFrame:
    """Shop-process problems: missing days, voids, bill discounts, returns, tests, power cuts."""
    rng = stream(seed, "bill mess")
    rates, counts = config["rates"], config["counts"]
    file = pos["month"].map(pos_file_name)
    date = pos["when"].dt.normalize()

    # Missing exports: separate days in the middle of a month.
    middle = days_open[(days_open.day > 3) & (days_open.day < 27)]
    slots = np.array_split(np.asarray(middle), counts["missing_export_day"])
    missing = pd.DatetimeIndex([rng.choice(slot) for slot in slots])
    lost = date.isin(missing)
    for row in pos[lost].itertuples():
        log.add(row[1], file[row.Index], "missing_export", row.when.date(), "")
    log.plan(
        "missing_export_day", "days", len(days_open), counts["missing_export_day"],
        date[lost].nunique(),
    )  # fmt: skip
    pos = pos[~lost].reset_index(drop=True)
    pos["order"] = np.arange(len(pos), dtype=float)

    sales = pos[pos["kind"] == "sale"]
    bills = sales["bill_no"].unique()
    back = pos.loc[pos["kind"] == "return", "bill_no"].str[2:]
    plain = sales[~sales["bill_no"].isin(back)]

    # Voids: the wrong bill stays, followed by a corrected copy.
    count = round(rates["void_bill"] * len(bills))
    voided = choose(rng, plain["bill_no"].unique(), count)
    wrong = pos[pos["bill_no"].isin(voided)].copy()
    wrong["quantity"] += (~wrong["bill_no"].duplicated()).astype(int)
    wrong["net"] = wrong["quantity"] * wrong["rate"] - wrong["discount"]
    wrong = wrong.assign(_id="V-" + wrong["_id"], kind="void", payment="VOID")
    wrong["order"] = wrong.groupby("bill_no")["order"].transform("min") - 0.5
    for row in wrong.itertuples():
        log.add(row[1], pos_file_name(row.month), "void_bill", row.bill_no, f"{row.bill_no}-A")
    pos.loc[pos["bill_no"].isin(voided), "bill_no"] += "-A"
    log.plan("void_bill", "bills", len(bills), rates["void_bill"], len(voided))

    # Bill discounts: one extra line instead of a discount on each item.
    totals = plain.groupby("bill_no", sort=False)["discount"].sum()
    options = totals.index[(totals > 0) & ~totals.index.isin(voided)]
    chosen = choose(rng, options, round(rates["bill_discount"] * len(bills)))
    touched = pos["bill_no"].isin(chosen)
    extra = pos[touched].drop_duplicates("bill_no", keep="last").copy()
    extra["net"] = -extra["bill_no"].map(totals)
    extra["_id"], extra["order"] = "B-" + extra["_id"], extra["order"] + 0.5
    extra = extra.assign(kind="bill_discount", code="", name="BILL DISCOUNT", sku="")
    extra[["quantity", "rate", "discount"]] = 0
    for row in pos[touched].itertuples():
        log.add(row[1], pos_file_name(row.month), "bill_discount", row.discount, 0)
    pos.loc[touched, "discount"] = 0
    pos.loc[touched, "net"] = pos["quantity"] * pos["rate"]
    log.plan("bill_discount", "bills", len(bills), rates["bill_discount"], len(chosen))

    # Returns without a link to the original bill.
    returns = pos.index[pos["kind"] == "return"]
    chosen = choose(rng, returns, round(rates["unlinked_return"] * len(returns)))
    for number, i in enumerate(chosen, start=1):
        new = f"SR-{number:04d}"
        log.add(pos.at[i, "_id"], pos_file_name(pos.at[i, "month"]), "unlinked_return",
                pos.at[i, "bill_no"], new)  # fmt: skip
        pos.at[i, "bill_no"] = new
    log.plan("unlinked_return", "returns", len(returns), rates["unlinked_return"], len(chosen))

    # Test bills, on number 0.
    hosts = pos.loc[choose(rng, pos.index[pos["kind"] == "sale"], counts["test_bill"])].copy()
    hosts["_id"] = [f"T-{i:03d}" for i in range(1, len(hosts) + 1)]
    hosts["bill_no"] = np.where(hosts["layout"] == 1, "0", "INV-00000")
    hosts["order"] -= 0.7
    tests = hosts.assign(
        kind="test", sku="", code="", name="TEST", quantity=1, rate=1, discount=0, net=1,
        payment="CASH",
    )  # fmt: skip
    for row in tests.itertuples():
        log.add(row[1], pos_file_name(row.month), "test_bill", "", "TEST")
    log.plan("test_bill", "bills", len(bills), counts["test_bill"], len(tests))

    pos = pd.concat([pos, wrong, extra, tests]).sort_values("order", kind="stable")
    pos = pos.reset_index(drop=True)

    # Power cuts: the evening's bills were typed in the next morning.
    date = pos["when"].dt.normalize()
    evening = pos["when"].dt.hour >= config["power_cut_hour"]
    late_bills = pos[evening].groupby(date[evening])["bill_no"].nunique()
    after = late_bills.index + pd.Timedelta(days=1)
    good = after.isin(date.unique()) & (after.day != 1) & (late_bills >= 3).to_numpy()
    cuts = choose(rng, late_bills.index[good], counts["power_cut_day"])
    for day in pd.DatetimeIndex(cuts):
        rows = pos.index[(date == day) & evening]
        opening = day + pd.Timedelta(days=1, hours=10)
        place = pos.loc[rows, "bill_no"].ne(pos.loc[rows, "bill_no"].shift()).cumsum()
        for i, minute in zip(rows, place, strict=True):
            new = opening + pd.Timedelta(minutes=2 * int(minute))
            log.add(pos.at[i, "_id"], pos_file_name(pos.at[i, "month"]), "power_cut",
                    pos.at[i, "when"], new)  # fmt: skip
            pos.at[i, "when"] = new
    log.plan("power_cut_day", "days", len(days_open), counts["power_cut_day"], len(cuts))
    return pos


def corrupt_lines(
    pos: pd.DataFrame, products: pd.DataFrame, config: dict, log: Log, seed: int
) -> pd.DataFrame:
    """Typing mistakes inside bill lines."""
    rng, rates = stream(seed, "line mess"), config["rates"]
    categories = products.set_index("sku")["category"]
    genuine = pos["kind"].isin(["sale", "return"])
    base = int(genuine.sum())
    sales = rng.permutation(pos.index[pos["kind"] == "sale"])

    def note(i: int, error: str, original: Any, corrupted: Any) -> None:
        log.add(pos.at[i, "_id"], pos_file_name(pos.at[i, "month"]), error, original, corrupted)

    # A line gets at most one of these, otherwise nobody could say what went wrong.
    taken = 0
    chosen: dict[str, np.ndarray] = {}
    for error in ("misc_item", "missing_code", "quantity_typo", "rate_typo", "wrong_amount"):
        count = round(rates[error] * base)
        chosen[error] = np.sort(sales[taken : taken + count])
        taken += count
        log.plan(error, "lines", base, rates[error], count)
    for i in chosen["misc_item"]:
        note(i, "misc_item", f"{pos.at[i, 'code']}|{pos.at[i, 'name']}", "MISC ITEM")
        pos.loc[i, ["code", "name"]] = ["", "MISC ITEM"]
    for i in chosen["missing_code"]:
        note(i, "missing_code", pos.at[i, "code"], "")
        pos.at[i, "code"] = ""
    for i in chosen["quantity_typo"]:
        note(i, "quantity_typo", pos.at[i, "quantity"], pos.at[i, "quantity"] * 10)
        pos.at[i, "quantity"] *= 10
    for i in chosen["rate_typo"]:
        rate = int(pos.at[i, "rate"])
        new = rate * 10 if rng.random() < 0.5 else rate // 10
        note(i, "rate_typo", rate, new)
        pos.at[i, "rate"] = new
        pos.at[i, "discount"] = min(pos.at[i, "discount"], new)
    # The till calculates the amount, so it follows the typing mistake.
    typed = np.concatenate([chosen["quantity_typo"], chosen["rate_typo"]])
    pos.loc[typed, "net"] = pos["quantity"] * pos["rate"] - pos["discount"]
    for i in chosen["wrong_amount"]:
        new = pos.at[i, "net"] + int(rng.choice([-500, -100, -50, 50, 100, 500]))
        note(i, "wrong_amount", pos.at[i, "net"], new)
        pos.at[i, "net"] = new

    named = pos.index[genuine & (pos["name"] != "MISC ITEM")]
    count = round(rates["name_variant"] * base)
    for i in choose(rng, named, count):
        old = pos.at[i, "name"]
        pos.at[i, "name"] = name_variant(old, categories[pos.at[i, "sku"]], rng)
        note(i, "name_variant", old, pos.at[i, "name"])
    log.plan("name_variant", "lines", base, rates["name_variant"], count)

    old_till = genuine & (pos["layout"] == 1)
    count = round(rates["lost_leading_zero"] * int(old_till.sum()))
    for i in choose(rng, pos.index[old_till & (pos["code"] != "")], count):
        note(i, "lost_leading_zero", pos.at[i, "code"], pos.at[i, "code"].lstrip("0"))
        pos.at[i, "code"] = pos.at[i, "code"].lstrip("0")
    log.plan("lost_leading_zero", "lines of the old till", int(old_till.sum()),
             rates["lost_leading_zero"], count)  # fmt: skip
    return pos


def page_layout(text: pd.DataFrame, headers: list[str], shop: str, title: str, page_lines: int):
    """Add what a till prints around its data: banner, daily subtotals and page numbers."""
    blank = [""] * len(headers)

    def cells(**values: str) -> list[str]:
        return [values.get(f"c{i}", "") for i in range(len(headers))]

    name = headers.index("Item Name" if "Item Name" in headers else "Description")
    quantity = name + 1
    amount = headers.index("Amount" if "Amount" in headers else "NetTotal")
    payment = amount + 1
    rows = [cells(c0=shop), cells(c0=title), blank, headers]
    body: list[list[str]] = []
    dates = text[headers[1]].str.split(" ").str[0]
    for _, part in text.groupby(dates.ne(dates.shift()).cumsum()):
        body += part[headers].values.tolist()
        valid = part[part[headers[payment]] != "VOID"]
        units = pd.to_numeric(valid[headers[quantity]], errors="coerce").sum()
        total = pd.to_numeric(valid[headers[amount]]).sum()
        body.append(
            cells(
                **{f"c{name}": "Sub Total", f"c{quantity}": f"{units:.0f}"},
                **{f"c{amount}": f"{total:.0f}"},
            )
        )
    pages = -(-len(body) // page_lines)
    for page in range(pages):
        rows += body[page * page_lines : (page + 1) * page_lines]
        rows.append(cells(c0=f"Page {page + 1} of {pages}"))
    return rows


def corrupt_files(
    pos: pd.DataFrame, config: dict, log: Log, seed: int
) -> dict[str, tuple[list[list[str]], str]]:
    """Format every POS file and add the problems that belong to whole files."""
    rng, rates, counts = stream(seed, "file mess"), config["rates"], config["counts"]
    genuine = pos["kind"].isin(["sale", "return"])
    base = int(genuine.sum())
    styled = set(pos.loc[choose(rng, pos.index[genuine], round(rates["price_format"] * base)),
                         "_id"])  # fmt: skip
    log.plan("price_format", "lines", base, rates["price_format"], len(styled))

    months = sorted(pos["month"].unique())
    switch = NEW_TILL.strftime("%Y-%m")
    scientific = set(
        choose(rng, [m for m in months if m >= switch], counts["scientific_barcode_file"])
    )
    # Repeated lines must be exact copies, so both files need the same layout and full barcodes.
    pairs = [
        month
        for month, following in zip(months, months[1:], strict=False)
        if following != switch and not {month, following} & scientific
    ]
    overlapping = set(choose(rng, pairs, counts["overlapping_file"]))
    cp1252 = set(choose(rng, months, counts["windows_1252_file"]))
    for error, group in (
        ("overlapping_file", overlapping),
        ("windows_1252_file", cp1252),
        ("scientific_barcode_file", scientific),
    ):
        log.plan(error, "files", len(months), counts[error], len(group))

    extra_lines = pos.loc[pos["kind"] == "bill_discount", "_id"]
    tables = {}
    for layout, headers in POS_HEADERS.items():
        text = format_pos(pos, layout)
        rate = headers[headers.index("Qty" if layout == 1 else "Quantity") + 1]
        for i in text.index[text["_id"].isin(styled)]:
            new = price_style(text.at[i, rate], rng)
            log.add(text.at[i, "_id"], pos_file_name(text.at[i, "month"]), "price_format",
                    text.at[i, rate], new)  # fmt: skip
            text.at[i, rate] = new
        amounts_only = headers[headers.index(rate) - 1 : headers.index(rate) + 2]
        text.loc[text["_id"].isin(extra_lines), amounts_only] = ""
        tables.update(dict(iter(text.groupby("month"))))

    files = {}
    for number, month in enumerate(months):
        text, name = tables[month], pos_file_name(month)
        headers = POS_HEADERS[2 if month >= switch else 1]
        if month in overlapping:
            following = tables[months[number + 1]]
            dates = following[headers[1]].str.split(" ").str[0]
            repeated = following[dates.isin(dates.unique()[: int(rng.integers(1, 3))])]
            for row_id in repeated["_id"]:
                log.add(row_id, name, "exact_duplicate", "", "line of the next month's file")
            text = pd.concat([text, repeated], ignore_index=True)
        if month in scientific:
            text = text.copy()
            has_code = text["Barcode"] != ""
            full = text.loc[has_code, "Barcode"]
            short = full.astype(float).map("{:.5E}".format)
            for row_id, old, new in zip(text.loc[has_code, "_id"], full, short, strict=True):
                log.add(row_id, name, "scientific_barcode", old, new)
            text.loc[has_code, "Barcode"] = short
        if month in cp1252:
            log.add("", name, "windows_1252_file", "utf-8", "cp1252")
        title = f"Sales Report {pd.Timestamp(month + '-01').strftime('%B %Y')}"
        rows = page_layout(text, headers, config["shop_name"], title, config["page_lines"])
        files[name] = (rows, "cp1252" if month in cp1252 else "utf-8")
    return files


def corrupt_stock(stock: pd.DataFrame, rate: float, log: Log, seed: int) -> pd.DataFrame:
    """Unrecorded deliveries make the register too low until somebody counts the shelf."""
    rng = stream(seed, "stock mess")
    stock = stock.sort_values(["Item Code", "Date"], kind="stable").reset_index(drop=True)
    codes = stock["Item Code"].to_numpy()
    opening, closing = stock["Opening"].to_numpy().copy(), stock["Closing"].to_numpy().copy()
    remarks = stock["Remarks"].to_numpy(dtype=object).copy()
    used = np.zeros(len(stock), dtype=bool)
    left = wanted = round(rate * len(stock))
    while left:
        length = min(int(rng.integers(3, 15)), left)
        start = int(rng.integers(1, len(stock) - length - 1))
        around = slice(start - 1, start + length + 1)  # keep a correct row on each side
        if used[around].any() or len(set(codes[around])) > 1:
            continue
        run = slice(start, start + length)
        missing = int(closing[run].min()) + int(rng.integers(1, 4))
        for i in range(start, start + length):
            log.add(stock.at[i, "_id"], STOCK_FILE, "wrong_stock", closing[i], closing[i] - missing)
        closing[run] -= missing
        opening[start + 1 : start + length] -= missing
        remarks[start + length] = "Stock take"
        used[around] = True
        left -= length
    log.plan("wrong_stock", "register rows", len(stock), rate, wanted)
    stock = stock.assign(Opening=opening, Closing=closing, Remarks=remarks)
    return stock.sort_values(["Date", "Item Code"], ignore_index=True)


def corrupt_snapshots(table: pd.DataFrame, rates: dict, log: Log, seed: int) -> pd.DataFrame:
    """Days without a snapshot, and titles or pack sizes that differ from ours."""
    rng = stream(seed, "snapshot mess")
    days = table["Date"].unique()
    missing = choose(rng, days, round(rates["missing_snapshot_day"] * len(days)))
    for day in missing:
        log.add("", f"competitors/snapshots_{day[:7]}.csv", "missing_snapshot_day", day, "")
    log.plan("missing_snapshot_day", "days", len(days), rates["missing_snapshot_day"], len(missing))
    table = table[~table["Date"].isin(missing)].reset_index(drop=True)

    count = round(rates["competitor_title"] * len(table))
    rows = choose(rng, table.index, count)
    titles, prices = table["Title"].to_numpy(dtype=object).copy(), table["Price"].to_numpy().copy()
    ids, dates = table["_id"].to_numpy(), table["Date"].to_numpy()
    for i, kind in zip(rows, rng.random(count), strict=True):
        old_title, old_price = titles[i], prices[i]
        if kind < 0.3:
            titles[i] = f"{old_title} (Pack of 2)"
            prices[i] = round(old_price * 1.9, -1)
        elif kind < 0.65:
            titles[i] = " ".join(old_title.split()[: max(3, len(old_title.split()) // 2)])
        else:
            titles[i] = f"{old_title.upper()} BEST PRICE"
        log.add(ids[i], f"competitors/snapshots_{dates[i][:7]}.csv", "competitor_title",
                f"{old_title}|{old_price}", f"{titles[i]}|{prices[i]}")  # fmt: skip
    log.plan("competitor_title", "rows", len(table), rates["competitor_title"], count)
    return table.assign(Title=titles, Price=prices)


def corrupt(
    exports: Exports, products: pd.DataFrame, days_open: pd.DatetimeIndex, config: dict, seed: int
) -> Mess:
    """Return messy copies of all tables. The clean exports stay unchanged."""
    log = Log()
    pos = corrupt_bills(exports.pos.copy(), config, days_open, log, seed)
    pos = corrupt_lines(pos, products, config, log, seed)
    files = corrupt_files(pos, config, log, seed)
    stock = corrupt_stock(exports.stock, config["rates"]["wrong_stock"], log, seed)
    snapshots = corrupt_snapshots(exports.snapshots, config["rates"], log, seed)
    return Mess(
        exports=replace(exports, pos=pos, stock=stock, snapshots=snapshots),
        pos_files=files,
        log=pd.DataFrame(log.rows, columns=LOG_COLUMNS),
        rates=pd.DataFrame(log.planned),
    )
