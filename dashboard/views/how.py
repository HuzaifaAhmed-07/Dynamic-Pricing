"""How it works: the steps, the mess, the cleaning scores and what is real."""

from html import escape

import pandas as pd
import streamlit as st
import ui

from pricing import service
from pricing.paths import REPORTS_DIR

STEPS = [
    ("Collect", "Real products and prices from Pakistani stores, and some demand patterns from "
                "real Pakistani online orders."),
    ("Simulate", "Two years of shop sales, exported as messy till and online files. The true "
                 "answers are locked away."),
    ("Clean and learn", "Repair the files, forecast next week's sales, and measure how price "
                        "changes demand."),
    ("Decide", "Try prices around today's, keep those within the shop's limits, and suggest the "
               "one with the most profit, or hold."),
    ("Check", "Only now open the true answers, and score the cleaning, the forecast and the "
              "prices."),
]  # fmt: skip
SAMPLE = ("SalesReport_Oct-2026.csv", 50, 57)  # one page break, with five kinds of mess
SCORES = {
    "lines with the correct product, till and online": "Sales lines matched to the right product",
    "exact duplicates left": "Duplicate lines left in",
    "genuine rows wrongly deleted": "Genuine lines deleted by mistake",
    "quantity typos repaired": "Quantity typing errors repaired",
    "rate typos repaired": "Price typing errors repaired",
    "total units, everything included": "Units recovered, of all units ordered",
    "any stock-out: recall": "Stock-out days found",
    "any stock-out: precision": "Days called stock-out that really were",
}
SOURCES = [
    ("Real", "Product models, current store prices, and the dates of Eid and Ramadan."),
    ("Measured", "Weekdays, discounts and online cancellations, from real Pakistani orders of 2016 "
                 "to 2018. Online months follow them at half strength."),
    ("Told to us", "Sales a day, the August and September peak and counter returns, from an "
                   "interview with a shopkeeper."),
    ("Assumed", "Price sensitivity, unit costs, stock, past competitor prices, the size of sale "
                "days, refused orders, and cash on delivery only."),
    ("So", "This shows that the method works. It does not show that it would raise a real shop's "
           "profit."),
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
def cleaning_scores() -> pd.DataFrame:
    return pd.read_csv(REPORTS_DIR / "cleaning_score.csv").set_index("measure")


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

left, right = st.columns([1.15, 1], gap="medium")
with left, ui.card("scores"):
    scores = cleaning_scores().loc[list(SCORES)]
    ui.html("Cleaning repairs almost everything that can be repaired", "title")
    ui.html("Scored against the true sales, which the cleaning never sees.")
    rows = []
    for measure, name in SCORES.items():
        part, whole = scores.loc[measure, "count"].split(" of ")
        share = float(part.replace(",", "")) / float(whole.replace(",", ""))
        rows.append([name, f"{share:.1%}", f"{part} of {whole}"])
    ui.table(rows, ["Check", "Result", "Count"], ["", "number strong", "number"])
with right, ui.card("sources"):
    ui.html("The sales are simulated, the products are real", "title")
    ui.html("A real shop's records were not available, for privacy reasons.")
    ui.table([[f"<b>{kind}</b>", escape(text)] for kind, text in SOURCES], styles=["nowrap", ""])
