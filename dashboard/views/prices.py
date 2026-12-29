"""Home: which prices to change this week."""

from html import escape

import pandas as pd
import streamlit as st
import ui

from pricing import service

ALL = "All categories"
HOLDS = {
    "small_gain": "Expected gain is too small",
    "excluded": "Supply price shock",
    "no_allowed_price": "No price meets every limit",
    "weak_elasticity": "Effect of price is too uncertain",
    "few_price_changes": "Too few past price changes",
    "missing_inputs": "Price or cost is not known",
}
LIMITS = {
    "maximum_change": "change limit",
    "maximum_competitor_gap": "competitor limit",
    "minimum_margin": "margin limit",
    "minimum_cover_days": "low stock",
    "price_history": "past price range",
}


def short_reason(row: dict) -> str:
    """The full sentence is on the product's own page."""
    if row["action"] == "HOLD":
        return HOLDS[row["hold_reason"]]
    text = "Bigger margin" if row["price_change"] > 0 else "More sales"
    stops = [LIMITS[name] for name in row["active_limits"]]
    return f"{text}, up to {' and '.join(stops)}" if stops else text


def clear_filters() -> None:
    st.session_state.update(category=ALL, action="All", words="")


def download(rows: list[dict]) -> bytes:
    """The rows on the screen, with the full reason. The mark at the start is for Excel."""
    table = pd.DataFrame(
        {
            "Code": row["sku"],
            "Product": row["name"],
            "Category": ui.CATEGORIES[row["category"]],
            "Action": ui.action_of(row)[1],
            "Current price (Rs.)": row["current_price"],
            "Suggested price (Rs.)": row["new_price"],
            "Change (%)": round(row["price_change"] * 100, 1),
            "Simulated competitor price (Rs.)": row["simulated_competitor_price"],
            "Expected profit gain (%)": round(row["expected_gain"] * 100, 1),
            "Reason": row["reason"],
        }
        for row in rows
    )
    return table.to_csv(index=False).encode("utf-8-sig")


def cells(row: dict) -> list[str]:
    icon, word = ui.action_of(row)
    hold = word == "Hold"
    name = ui.link(row["name"], f"product?product={row['sku']}", new_tab=False)
    return [
        f"{name}<br><small>{row['sku']}</small>",
        escape(ui.CATEGORIES[row["category"]]),
        ui.rupees(row["current_price"]),
        f"<b>{ui.rupees(row['new_price'])}</b>",
        f"{icon} {word}" if hold else f"{icon} {word} {abs(row['price_change']):.1%}",
        ui.rupees(row["simulated_competitor_price"]),
        "0%" if hold else ui.percent(row["expected_gain"]),
        escape(short_reason(row)),
    ]


found = service.recommendations()
week = found["products"][0]["week_from"]
ui.html(f"{found['to_change']} prices to change, {found['to_hold']} to hold", "headline")
ui.html(
    f"Expected profit {ui.percent(found['expected_gain'])} for the whole shop in the week from "
    f"{ui.day(week)}. This is a forecast; \u201cDoes it work?\u201d shows how the advice tested.",
    "sentence",
)

if "words" not in st.session_state:
    clear_filters()
words, category, action, save = st.columns(
    [4, 2.4, 3.2, 1.8], gap="medium", vertical_alignment="center"
)
words.text_input(
    "Search", key="words", placeholder="Search by name, category or code",
    icon=":material/search:", label_visibility="collapsed",
)  # fmt: skip
category.selectbox(
    "Category", [ALL, *ui.CATEGORIES], key="category", label_visibility="collapsed",
    format_func=lambda name: ui.CATEGORIES.get(name, name),
)  # fmt: skip
action.segmented_control(
    "Advice", ["All", "Raise", "Cut", "Hold"], key="action", required=True,
    label_visibility="collapsed",
)  # fmt: skip

wanted = st.session_state["words"].strip().lower()
rows = [
    row
    for row in found["products"]
    if st.session_state["category"] in (ALL, row["category"])
    and st.session_state["action"] in ("All", ui.action_of(row)[1])
    and wanted in ui.product_label(row).lower()
]
rows.sort(key=lambda row: (row["action"] == "HOLD", -row["expected_gain"]))
save.download_button(
    "Download CSV", download(rows), f"prices_{week}.csv", "text/csv", disabled=not rows,
    icon=":material/download:", on_click="ignore", width="stretch",
)  # fmt: skip

with ui.card("prices_table"):
    if rows:
        shown = f"{len(rows)} of {len(found['products'])} products"
        ui.html(f"{shown}, largest expected gain first. Choose a product to see why.")
        ui.table(
            [cells(row) for row in rows],
            ["Product", "Category", "Current", "Suggested", "Change", "Competitor<br>(simulated)",
             "Expected profit", "Reason"],
            ["nowrap", "nowrap", "number", "number", "nowrap", "number", "number", ""],
            "rows",
        )  # fmt: skip
    else:
        ui.html("No product matches these filters", "title")
        ui.html("Try a shorter search, or show all products again.")
        st.button("Clear filters", on_click=clear_filters)
