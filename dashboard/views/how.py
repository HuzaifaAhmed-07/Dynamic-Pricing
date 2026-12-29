"""How it works: from raw sales files to a price, with a sample and counts of the cleaning."""

from html import escape

import pandas as pd
import streamlit as st
import ui

from pricing import service
from pricing.paths import REPORTS_DIR

STEPS = [
    ("Collect", "Till exports, online orders, stock counts, purchases and competitor prices."),
    ("Clean", "Remove junk and duplicates, repair typing errors, and match sales to "
              "products."),
    ("Forecast", "Predict next week's sales of each product from past sales, prices and the "
                 "calendar."),
    ("Measure", "Estimate how much sales change when the price changes, for each category."),
    ("Advise", "Try prices around today's, keep those within the shop's limits, and suggest the "
               "one with the most profit, or hold."),
]  # fmt: skip
SAMPLE = ("SalesReport_Oct-2026.csv", 50, 57)  # one page break, with five kinds of mess
# What the cleaning did, and the lines of the cleaning log that count it: source, step, reasons.
COUNTS = [
    ("Headings, subtotals and page numbers removed", "pos", "junk rows", None),
    ("Duplicate till lines removed", "pos", "duplicates", None),
    ("Test and voided till lines removed", "pos", "voids and tests", None),
    ("Prices written as text turned into numbers", "pos", "types", None),
    ("Products found by name, code missing", "pos", "item matching", ["name"]),
    ("Damaged product codes repaired", "pos", "item matching",
     ["rounded barcode and name", "code, zeros restored"]),
    ("Price and quantity typing errors corrected", "pos", "typos",
     ["rate has an extra zero", "rate misses a zero", "quantity has an extra zero"]),
    ("Online orders moved to the correct day", "online", "time zone", None),
    ("Stock counts marked as not reliable", "stock", "wrong counts", None),
    ("Competitor listings removed as a poor match", "competitors", "item matching", None),
]  # fmt: skip


def mark_mess(row: list[str]) -> list[str]:
    """Bill, code, product, price and amount of a raw line, with what is wrong highlighted."""
    row = [escape(cell) for cell in row]
    if not row[1]:  # a page number or a subtotal, not a sale
        text = " ".join(cell for cell in row if cell)
        return [f"<mark>{text}</mark>"]
    bill, code, name, price, amount = row[0], row[2], row[3], row[5], row[7]
    if not code:
        code = "<mark>missing</mark>"
    if "Haedset" in name:
        name = f"<mark>{name}</mark>"
    if not price.isdigit():
        price = f"<mark>{price}</mark>"
    return [bill, code, name, price, amount]


@st.cache_data
def sample() -> tuple[list[list[str]], pd.DataFrame]:
    return service.till_sample(*SAMPLE)


@st.cache_data
def cleaning_counts() -> list[tuple[str, int, int]]:
    """What was done, on how many lines, and how many lines that step read."""
    log = pd.read_csv(REPORTS_DIR / "cleaning_log.csv")
    counts = []
    for name, source, step, reasons in COUNTS:
        rows = log[(log["source"] == source) & (log["step"] == step)]
        read = int(rows["rows_in"].iloc[0])
        if reasons:
            rows = rows[rows["reason"].isin(reasons)]
        counts.append((name, int(rows["changed"].sum() + rows["removed"].sum()), read))
    return counts


ui.html("From a messy till export to a price", "headline")
with ui.card("steps"):
    steps = "".join(f"<li><b>{escape(name)}</b>{escape(text)}</li>" for name, text in STEPS)
    st.html(f'<ol class="steps">{steps}</ol>')

raw, clean = sample()
left, right = st.columns([1.15, 1], gap="medium")
with left, ui.card("raw"):
    ui.html("What the till gives us", "title")
    ui.html(f"{len(raw)} lines of the October 2026 export. Problems are highlighted.")
    ui.table(
        [mark_mess(row) for row in raw], ["Bill", "Code", "Product", "Price", "Amount"],
        ["nowrap", "", "", "number", "number"],
    )  # fmt: skip
with right, ui.card("clean"):
    ui.html("What the models get", "title")
    ui.html(f"The same {len(clean)} sales, with our own product codes and names.")
    ui.table(
        [
            [f"{row.date:%Y-%m-%d}", row.sku, escape(row.name_), f"{row.rate:,.0f}",
             f"{row.amount:,.0f}"]
            for row in clean.rename(columns={"name": "name_"}).itertuples()
        ],
        ["Date", "Code", "Product", "Price", "Paid"],
        ["nowrap", "", "", "number", "number"],
    )  # fmt: skip

with ui.card("counts"):
    ui.html("What the cleaning changed", "title")
    ui.table(
        [[name, f"{count:,}", f"{read:,}"] for name, count, read in cleaning_counts()],
        ["Repair", "Lines", "Lines checked"], ["", "number strong", "number"],
    )  # fmt: skip
