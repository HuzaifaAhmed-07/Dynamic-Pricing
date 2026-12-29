"""Does it work? The only page that shows results scored against the truth, from reports/."""

import re

import charts
import pandas as pd
import streamlit as st
import ui

from pricing.paths import REPORTS_DIR

SCENARIOS = {
    "A": "A. Usual markups are right",
    "B": "B. Usual markups are wrong",
    "C": "C. Demand is a straight line",
}
MAIN = "controlled_midpoint"  # the version the engine uses
SENSITIVITY_CHECK = "elasticity_error"


@st.cache_data
def report(name: str) -> pd.DataFrame:
    return pd.read_csv(REPORTS_DIR / name)


def show_pricing() -> None:
    table = report("wrong_assumptions.csv")
    gains = table.set_index(["scenario", "method"])["average_gain"]
    wins = table.set_index(["scenario", "method"])["engine_better_in_seeds"]
    beaten = [name for name in SCENARIOS if gains[name, "engine"] > gains[name, "cost_plus"]]
    lost = [name for name in SCENARIOS if name not in beaten]
    ui.html(
        f"Our engine beats cost-plus in scenario {' and '.join(beaten)}. "
        f"Cost-plus wins in {' and '.join(lost)}",
        "title",
    )
    ui.html(
        "Dot: average of 10 simulated shops. Line: worst to best shop. Cost-plus means cost plus "
        "each category's usual markup."
    )
    ui.chart(charts.scenario_gains(table, SCENARIOS), "gains")
    left, right = st.columns(2, gap="large")
    with left:
        ui.html(
            "When the shop's usual markups are already right (A and C), copying them is hard to "
            f"beat: our engine won in {wins['A', 'cost_plus']:.0f} of 10 shops in A and in "
            f"{wins['C', 'cost_plus']:.0f} of 10 in C. When they are wrong (B), it won in "
            f"{wins['B', 'cost_plus']:.0f} of 10.",
            "sentence",
        )
    with right:
        ui.html(
            "B and C were designed after we saw the result of A, so they explain when the engine "
            "helps. They do not prove it is better in general. Each was run once, and nothing was "
            "tuned afterwards.",
            "sentence",
        )


def show_forecast() -> None:
    table = report("forecast_scores.csv")
    final = table[table["period"].str.startswith("final") & (table["view"] == "all")]
    final = final.set_index("model")
    errors = final["wape"]
    better = errors["boosting"] < errors["average_4w"]
    ui.html(
        f"Boosting {'beats' if better else 'does not beat'} the 4-week average on unseen weeks",
        "title",
    )
    ui.html("Error: units forecast wrongly, as a share of units sold. Lower is better.")
    figure = charts.forecast_errors(
        [
            ("Boosting (used)", errors["boosting"], charts.ENGINE),
            ("Random Forest", errors["forest"], charts.FOREST),
            ("4-week average", errors["average_4w"], charts.PALE),
            ("Same as last week", errors["last_week"], charts.PALE),
        ],
        final["noise_limit_wape"].iloc[0],
    )
    ui.chart(figure, "forecast")
    ui.html(
        "Noise limit: the error left even when true average demand is known, because daily sales "
        f"are partly chance. Boosting also ran {final.loc['boosting', 'bias']:.0%} too high."
    )


def show_sensitivity() -> None:
    table = report("elasticity_scores.csv")
    table = table[table["version"] == MAIN].assign(name=lambda t: t["category"].map(ui.CATEGORIES))
    held = int(table["interval_holds_true"].sum())
    gate = report("phase4_gate.csv").set_index("name").loc[SENSITIVITY_CHECK]
    target = re.search(r"at most ([\d.]+)", gate["check"]).group(1)
    missed = gate["passed"] == "FAIL"
    ui.html(
        f"Price sensitivity: {'one target was missed' if missed else 'the target was met'}, "
        f"{float(gate['result']):.3f} against {target}",
        "title",
    )
    ui.html(
        "Price sensitivity (elasticity) of \u22123 means a 1% higher price loses about 3% of sales."
    )
    ui.chart(charts.sensitivity(table), "sensitivity")
    steep = int((table["estimate"] < table["true"]).sum())
    ui.html(
        f"The average miss is {table['error_abs'].mean():.3f}. All ranges are wide: {held} of "
        f"{len(table)} hold the true value, but {steep} of {len(table)} estimates are too steep, "
        "so the engine cuts prices too readily."
    )


ui.html("The engine helps, but simple cost-plus is often better", "headline")
ui.html(
    "Sales are simulated, so the true answer is known and every method can be scored against it.",
    "sentence",
)
with ui.card("gains"):
    show_pricing()
left, right = st.columns(2, gap="medium")
with left, ui.card("forecast"):
    show_forecast()
with right, ui.card("sensitivity"):
    show_sensitivity()
