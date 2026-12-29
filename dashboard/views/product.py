"""One product: the profit curve, the advice and the limits behind it."""

from html import escape

import charts
import pandas as pd
import streamlit as st
import ui

from pricing import service

DEMO = "04760"
SLIDERS = {
    "minimum_margin": "Minimum margin",
    "maximum_competitor_gap": "Largest gap from competitor",
    "maximum_change": "Largest price change",
}
AIMS = {"profit": "Aim for profit", "revenue": "Aim for revenue"}
TITLES = {
    "small_gain": "No allowed price beats today's price by enough",
    "no_allowed_price": "No price meets every limit",
    "weak_elasticity": "The effect of price is too uncertain to act on",
    "missing_inputs": "Its price history is not known",
    "few_price_changes": "Too few past price changes to act on",
}


def reset_limits() -> None:
    for name, share in service.load().rules["limits"].items():
        if name in SLIDERS:
            st.session_state[name] = round(share * 100)


def choose() -> None:
    """Open the product picked in the search box, and empty the box for the next search."""
    st.session_state["sku"] = st.session_state["search"]
    st.session_state["search"] = None


def back_to_profit() -> None:
    st.session_state["aim"] = "profit"


def show_curve(advice: dict, found: dict) -> None:
    """The main chart, with the current, suggested and competitor prices on it."""
    change, aim = advice["action"] == "CHANGE", advice["objective"]
    if change:
        title = f"{ui.rupees(advice['new_price'])} earns the most {aim} of all allowed prices"
    else:
        title = TITLES[advice["hold_reason"]]
    ui.html(title, "title")
    marks = [("Current" if change else "Keep", advice["current_price"], charts.CURRENT)]
    if advice["simulated_competitor_price"] is not None:
        marks.append(("Competitor", advice["simulated_competitor_price"], charts.MUTED))
    if change:  # last, so it stays on top if two prices are equal
        marks.append(("Suggested", advice["new_price"], charts.ENGINE))
    band = (found["allowed_low"], found["allowed_high"])
    figure = charts.price_curve(found["points"], aim, band, marks, found["best"])
    ui.chart(figure, "curve", height="stretch")
    ui.html(
        f"Hover over the curve to see rupees a week, about {service.load().forecast_bias:.0%} high "
        "like the forecast. The competitor is simulated."
    )


def show_no_curve(advice: dict) -> None:
    ui.html("No price advice for this product", "title")
    if advice["hold_reason"] == "excluded":
        ui.html(
            "Memory prices jumped in every shop at once because of a supply price shock. Past "
            "sales therefore cannot show what our own price does to demand, and any suggested "
            "price would be a guess. We still forecast sales.",
            "sentence",
        )
    else:
        ui.html("Its price, cost or price history is not known.", "sentence")


def show_advice(advice: dict, found: dict) -> None:
    icon, word = ui.action_of(advice)
    changes = {"profit": 0.0, "revenue": 0.0}
    if advice["action"] == "CHANGE":
        row = found["points"].set_index("price").loc[advice["new_price"]]
        changes = {name: row[f"{name}_change"] for name in changes}
    if advice["objective"] == "revenue" and changes["profit"] < 0:
        loss = -changes["profit"]
        ui.warning(f"Not recommended: profit falls {loss:.{0 if loss >= 0.01 else 1}%}")
        st.button("Back to profit", on_click=back_to_profit, type="primary")
    price = ui.rupees(advice["new_price"])
    ui.html(f"{icon} {word} {'at' if word == 'Hold' else 'to'} {price}", "headline")
    if advice["action"] == "CHANGE":
        text = f"{ui.percent(changes['profit'])} expected profit"
        if advice["objective"] == "revenue":
            text = (
                f"{ui.percent(changes['revenue'])} revenue, {ui.percent(changes['profit'])} profit"
            )
        ui.html(text, "gain")
    ui.html(advice["reason"], "sentence")


def show_sales(weeks: pd.DataFrame, coming: dict) -> None:
    ui.html(f"About {coming['expected_units']:.1f} sales expected next week", "title")
    ui.html("Units sold each week. Pale: closed, out of stock or missing data on some days.")
    figure = charts.weekly_sales(weeks, pd.Timestamp(coming["week_from"]), coming["expected_units"])
    ui.chart(figure, "sales")
    ui.html(
        f"Across all products, weekly forecasts miss by about {coming['typical_weekly_error']:.0%} "
        "of what is sold. Slow sellers are harder to forecast."
    )


def show_prices(weeks: pd.DataFrame) -> None:
    change = round(weeks["price"].iloc[-1] / weeks["price"].iloc[0] - 1, 2)
    against = f"{abs(change):.0%} {'higher' if change > 0 else 'lower'} than"
    ui.html(f"Our price is {against if change else 'the same as'} a year ago", "title")
    ui.html("Price at the end of each week. The competitor price is simulated.")
    ui.chart(charts.price_history(weeks), "price_history")


def show_simulated(sku: str, advice: dict, until) -> None:
    used = advice["hold_reason"] != "excluded"
    ui.html(
        "Competitor price used for the advice" if used else "Simulated competitor price", "title"
    )
    ui.html(f"Simulated, like our sales. Last day: {ui.day(until)}.")
    stores = int(service.get_item(sku)["n_stores"])
    source = f"Middle price of {stores} stores" if stores > 1 else "Competitor price"
    price = ui.rupees(advice["simulated_competitor_price"])
    ui.table([[source, price]], styles=["", "number strong"])


def show_scraped(prices: list[dict]) -> None:
    ui.html("Real store prices", "title")
    if not prices:
        ui.html("No real store price has been collected for this product.")
        return
    dates = sorted({row["scraped_on"] for row in prices})
    shown = " and ".join(ui.day(pd.Timestamp(date)) for date in dates)
    ui.html(f"Scraped on {shown}. For information only, not used for the advice.")
    rows = []
    for row in prices:
        price = ui.rupees(row["price"]) if row["listed"] else "no longer listed"
        if row["in_stock"] is False:
            price += ", out of stock"
        store = ui.link(ui.STORES.get(row["store"], row["store"]), row["url"])
        rows.append([store, escape(price)])
    ui.table(rows, styles=["", "number strong"])


items = {row["sku"]: row for row in service.products()}
names = {sku: ui.product_label(row) for sku, row in items.items()}
if "sku" not in st.session_state:
    st.session_state["sku"] = st.query_params.get("product")
sku = st.session_state["sku"] if st.session_state["sku"] in items else DEMO
st.session_state["sku"] = st.query_params["product"] = sku
if "maximum_change" not in st.session_state:
    reset_limits()

# The box is empty after every choice, so a click lets you type at once. The product is named below.
st.selectbox(
    "Search or choose a product", list(names), index=None, format_func=names.get, key="search",
    placeholder="Search or choose a product", icon=":material/search:", filter_mode="contains",
    on_change=choose, label_visibility="collapsed",
)  # fmt: skip
heading, switch = st.columns([2, 1], gap="medium", vertical_alignment="center")
with heading.container(gap="xxsmall"):
    ui.html(items[sku]["name"], "headline")
    ui.html(f"{ui.CATEGORIES[items[sku]['category']]}, code {sku}")
aim = switch.segmented_control(
    "What to aim for", list(AIMS), format_func=AIMS.get, default="profit", required=True,
    label_visibility="collapsed", key="aim",
)  # fmt: skip

main, side = st.columns([2, 1], gap="medium")
with side, ui.card("advice"):
    advice_place = st.container(gap="small")
    priced = not service.get_item(sku)["excluded_reason"]
    limits = {}
    for name, label in SLIDERS.items():
        low, high = (round(end * 100) for end in service.LIMIT_RANGES[name])
        limits[name] = (
            st.slider(label, low, high, key=name, format="%d%%", disabled=not priced) / 100
        )
    st.button("Reset limits", on_click=reset_limits, disabled=not priced)

advice = service.optimize(sku, limits, aim)
found = service.curve(sku, limits, aim)
weeks, coming, rivals = service.history(sku), service.forecast(sku), service.competitors(sku)
has_curve = not found["points"].empty
with advice_place:
    show_advice(advice, found)
with main, ui.card("curve" if has_curve else "no_curve"):
    if has_curve:
        show_curve(advice, found)
    else:  # the price history takes the place of the curve
        show_no_curve(advice)
        show_prices(weeks)

left, right = st.columns(2, gap="medium")
with left, ui.card("sales"):
    show_sales(weeks, coming)
if has_curve:
    with right, ui.card("prices"):
        show_prices(weeks)
    left, right = st.columns(2, gap="medium")
    with left, ui.card("simulated"):
        show_simulated(sku, advice, rivals["simulated_price_date"])
    with right, ui.card("scraped"):
        show_scraped(rivals["scraped_prices"])
else:
    with right:
        with ui.card("simulated"):
            show_simulated(sku, advice, rivals["simulated_price_date"])
        with ui.card("scraped"):
            show_scraped(rivals["scraped_prices"])
