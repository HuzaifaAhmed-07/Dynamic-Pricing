"""One Plotly template and every chart of the dashboard."""

from itertools import permutations, product

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import plotly.io as pio
from plotly.subplots import make_subplots

# One meaning per colour, on every page.
ENGINE = "#2459C4"  # our engine, its forecast and the suggested price
COST_PLUS = "#D9730D"
FOREST = "#12866F"
CURRENT = "#3A4358"  # the current price and what really sold
INK, MUTED, LINE = "#14213D", "#52607A", "#DCE2EB"
PALE = "#B4BCCB"
BAND = "rgba(36, 89, 196, 0.09)"
SMALL, LABEL = 14, 15  # text sizes; nothing in a chart is smaller than 14
ROW = 26  # height of one price label above the plot, in pixels

axis = {
    "gridcolor": "#EDF0F5", "linecolor": LINE, "zeroline": False, "fixedrange": True,
    "tickfont": {"size": SMALL, "color": MUTED}, "title": {"font": {"size": SMALL, "color": MUTED}},
    "automargin": True,
}  # fmt: skip
pio.templates["shop"] = go.layout.Template(
    layout={
        "font": {"family": "Archivo, sans-serif", "size": SMALL, "color": INK},
        "paper_bgcolor": "rgba(0,0,0,0)", "plot_bgcolor": "rgba(0,0,0,0)",
        "margin": {"l": 8, "r": 16, "t": 16, "b": 8},
        "showlegend": False, "dragmode": False, "bargap": 0.3,
        "xaxis": {**axis, "showgrid": False}, "yaxis": axis,
        "hoverlabel": {"bgcolor": "#FFFFFF", "bordercolor": LINE, "align": "left",
                       "font": {"family": "Archivo, sans-serif", "size": SMALL, "color": INK}},
    }
)  # fmt: skip


def label_places(
    places: list[float], lines: list[bool], width: float = 0.24
) -> list[tuple[int, str]]:
    """Row (0 is the lowest) and side of each price label, so that no line runs through a label.

    `places` are positions across the plot, 0 to 1, and `lines` says which of them have a line.
    Few enough to try every arrangement.
    """
    count = len(places)

    def faults(rows: tuple[int, ...], sides: tuple[str, ...]) -> int:
        total = 0
        for i, side in enumerate(sides):
            start, end = (
                (places[i], places[i] + width) if side == "left" else (places[i] - width, places[i])
            )
            total += 10 * (start < -0.08 or end > 1.02)  # would be cut off
            for j in range(count):
                crosses = rows[j] > rows[i] and start - 0.01 < places[j] < end + 0.01
                total += lines[j] and crosses
        return total

    options = product(permutations(range(count)), product(("left", "right"), repeat=count))
    rows, sides = min(options, key=lambda option: faults(*option))
    return list(zip(rows, sides, strict=True))


def widest_gap(low: float, high: float, lines: list[float]) -> float:
    """Middle of the widest part between `low` and `high` that no line crosses."""
    edges = sorted({low, high, *(x for x in lines if low < x < high)})
    pairs = list(zip(edges, edges[1:], strict=False))
    if not pairs:
        return low
    left, right = max(pairs, key=lambda pair: pair[1] - pair[0])
    return (left + right) / 2


def price_window(points: pd.DataFrame, band: tuple, shown: list[float]) -> tuple[float, float]:
    """The allowed prices and the prices in `shown`, plus a small margin."""
    if band[0] is None:
        return points["price"].min(), points["price"].max()
    low, high = min(band[0], *shown), max(band[1], *shown)
    margin = max(0.07 * (high - low), 0.01 * high)
    return max(low - margin, points["price"].min()), min(high + margin, points["price"].max())


def price_curve(
    points: pd.DataFrame,
    objective: str,
    band: tuple[float | None, float | None],
    marks: list[tuple[str, float, str]],
    best: float | None,
) -> go.Figure:
    """Change in profit at every price, or in revenue with profit beside it.

    `marks` holds label, price and colour of the prices to point out. The competitor may lie outside
    the window; it is then named at the edge, without a line.
    """
    fig = go.Figure(layout={"template": "shop", "height": 390})
    known = [price for label, price, _ in marks if label != "Competitor"]
    low, high = price_window(points, band, known)
    lines = ["profit"] if objective == "profit" else ["profit", "revenue"]
    change = {
        name: (lambda price, name=name: np.interp(price, points["price"], points[f"{name}_change"]))
        for name in lines
    }
    visible = np.unique([low, high, *points.loc[points["price"].between(low, high), "price"]])
    heights = np.concatenate([change[name](visible) for name in lines])
    bottom, top = heights.min(), heights.max()
    space = max(top - bottom, 0.01)

    inside = [low <= price <= high for _, price, _ in marks]
    drawn = [price for (_, price, _), shown in zip(marks, inside, strict=True) if shown]
    if band[0] is not None:
        # A single allowed price still needs a visible band.
        edge = max(0, 0.006 * (high - low) - (band[1] - band[0]) / 2)
        fig.add_vrect(band[0] - edge, band[1] + edge, fillcolor=BAND, line_width=0, layer="below")
        fig.add_annotation(
            x=widest_gap(*band, drawn), y=1, yref="paper", yanchor="top", yshift=-4,
            text="Allowed prices", showarrow=False, font={"size": SMALL, "color": MUTED},
        )  # fmt: skip
    fig.add_hline(0, line={"color": PALE, "width": 1})

    hover = points[["units", "profit", "revenue", "profit_change", "revenue_change"]]
    for name in lines:
        main = name == objective
        fig.add_scatter(
            x=points["price"], y=points[f"{name}_change"], mode="lines", name=name,
            line={"color": ENGINE if main else MUTED, "width": 3 if main else 2},
            customdata=hover, hoverinfo=None if main else "skip",
            hovertemplate=(
                "<b>Rs. %{x:,.0f}</b><br>"
                "Profit %{customdata[3]:+.1%} (Rs. %{customdata[1]:,.0f} a week)<br>"
                "Revenue %{customdata[4]:+.1%} (Rs. %{customdata[2]:,.0f} a week)<br>"
                "Sales %{customdata[0]:.1f} a week<extra></extra>"
            )
            if main
            else None,
        )  # fmt: skip
        if len(lines) > 1:  # name each line at its right end
            fig.add_annotation(
                x=1, xref="paper", y=float(change[name](high)), text=name.capitalize(),
                showarrow=False, xanchor="left", xshift=6, font={"size": SMALL, "color": INK},
            )  # fmt: skip

    # Each label has its own row above the plot, so close prices never overlap.
    places = [min(max((price - low) / (high - low), 0), 1) for _, price, _ in marks]
    rows = label_places(places, inside)
    for (label, price, color), (row, side), shown in zip(marks, rows, inside, strict=True):
        text = f"{label} <b>Rs. {price:,.0f}</b>"
        if shown:
            line = {"color": color, "width": 1.5}
            fig.add_shape(type="line", x0=price, x1=price, y0=0, y1=1, yref="paper", line=line)
            fig.add_shape(
                type="line", x0=price, x1=price, y0=0, y1=ROW * row + 22, yref="paper",
                ysizemode="pixel", yanchor=1, line=line,
            )  # fmt: skip
            fig.add_scatter(
                x=[price], y=[float(change[objective](price))], mode="markers", hoverinfo="skip",
                marker={"size": 11, "color": color, "line": {"color": "#FFFFFF", "width": 2}},
            )  # fmt: skip
        else:
            text = f"← {text}" if price < low else f"{text} →"
        fig.add_annotation(
            x=min(max(price, low), high), y=1, yref="paper", yanchor="bottom", yshift=ROW * row + 2,
            xanchor=side, xshift=6 if side == "left" else -6, text=text, showarrow=False,
            font={"size": LABEL, "color": INK},
        )  # fmt: skip

    if best is not None:
        height, step = float(change[objective](best)), 0.05 * (high - low)
        # Beside the point, on the side where the curve is lower.
        left = change[objective](best - step) > change[objective](best + step)
        if best + 0.2 * (high - low) > high:
            left = False
        elif best - 0.2 * (high - low) < low:
            left = True
        fig.add_scatter(
            x=[best], y=[height], mode="markers", hoverinfo="skip",
            marker={"size": 16, "color": ENGINE, "line": {"color": "#FFFFFF", "width": 3}},
        )  # fmt: skip
        fig.add_annotation(
            x=best, y=height, text=f"<b>Best allowed {height:+.1%}</b>".replace("-", "\u2212"),
            showarrow=False, xanchor="left" if left else "right", xshift=12 if left else -12,
            yanchor="bottom", yshift=8, bgcolor="#EBF0FA", borderpad=1,
            font={"size": LABEL, "color": INK},
        )  # fmt: skip
    fig.update_layout(
        margin={"t": ROW * len(marks) + 6, "r": 72 if len(lines) > 1 else 16}, hovermode="x"
    )
    fig.update_xaxes(range=[low, high], tickprefix="Rs. ", tickformat=",.0f", nticks=7)
    fig.update_yaxes(
        range=[bottom - 0.06 * space, top + 0.26 * space], nticks=7,
        tickformat=".0%" if space > 0.06 else ".1%",
        title_text=f"{'Profit' if len(lines) == 1 else 'Change'} against today's price",
        title_standoff=14,
    )  # fmt: skip
    return fig


def weekly_sales(weeks: pd.DataFrame, next_week: pd.Timestamp, forecast: float) -> go.Figure:
    """Units sold per week and the forecast. Pale weeks had days without normal selling."""
    fig = go.Figure(layout={"template": "shop", "height": 260})
    for full, color, note in (
        (True, CURRENT, ""),
        (False, PALE, "<br>Closed, out of stock or missing data on some days"),
    ):
        part = weeks[weeks["full_week"] == full]
        fig.add_bar(
            x=part["week_start"], y=part["units"], marker_color=color, width=5 * 86_400_000,
            hovertemplate="Week from %{x|%d %b %Y}<br><b>%{y:.0f} sold</b>" + note
            + "<extra></extra>",
        )  # fmt: skip
    fig.add_bar(
        x=[next_week],
        y=[forecast],
        marker_color=ENGINE,
        width=5 * 86_400_000,
        hovertemplate="Week from %{x|%d %b %Y}<br><b>%{y:.1f} expected</b><extra></extra>",
    )
    fig.add_annotation(
        x=next_week, y=forecast, text=f"Next week<br><b>{forecast:.1f}</b>", showarrow=False,
        xanchor="left", xshift=8, yanchor="middle", align="left",
        font={"size": SMALL, "color": INK},
    )  # fmt: skip
    fig.update_layout(barmode="overlay", margin_r=84)
    half = pd.Timedelta(days=4)
    fig.update_xaxes(
        range=[weeks["week_start"].iloc[0] - half, next_week + half], tickformat="%b %Y", nticks=6
    )
    fig.update_yaxes(title_text="Units a week", rangemode="tozero", nticks=5)
    return fig


def price_history(weeks: pd.DataFrame) -> go.Figure:
    """Our price and the median simulated competitor, at the end of each week."""
    fig = go.Figure(layout={"template": "shop", "height": 260})
    ends = weeks["week_start"] + pd.Timedelta(days=6)
    last = weeks[["price", "competitor_price"]].iloc[-1]
    for column, name, line in (
        ("competitor_price", "Competitor", {"color": MUTED, "width": 2, "dash": "dot"}),
        ("price", "Our price", {"color": CURRENT, "width": 2.5}),
    ):
        fig.add_scatter(
            x=ends, y=weeks[column], mode="lines", line={**line, "shape": "hv"}, name=name,
            hovertemplate=name + " <b>Rs. %{y:,.0f}</b><extra></extra>",
        )  # fmt: skip
        above = last[column] >= last.drop(column).iloc[0]
        fig.add_annotation(
            x=ends.iloc[-1], y=last[column], text=name, showarrow=False, xanchor="left",
            xshift=8, yanchor="bottom" if above else "top", font={"size": SMALL, "color": INK},
        )  # fmt: skip
    fig.update_layout(hovermode="x unified", margin_r=96)
    fig.update_xaxes(
        range=[ends.iloc[0], ends.iloc[-1]], tickformat="%b %Y", hoverformat="%d %b %Y", nticks=6
    )
    fig.update_yaxes(tickprefix="Rs. ", tickformat=",.0f", nticks=5)
    return fig


# From best to worst informed. Perfect knowledge is a yardstick, so it is hollow and dashed.
METHODS = {
    "perfect": ("Perfect knowledge", INK),
    "engine": ("Our engine", ENGINE),
    "cost_plus": ("Cost-plus", COST_PLUS),
    "forest_sweep": ("Random Forest", FOREST),
}


def scenario_gains(table: pd.DataFrame, titles: dict[str, str]) -> go.Figure:
    """Average gain of each method per scenario, with the worst and best of the ten shops."""
    fig = make_subplots(
        cols=len(titles), shared_yaxes=True, horizontal_spacing=0.03,
        subplot_titles=list(titles.values()),
    )  # fmt: skip
    names = [name for name, _ in METHODS.values()]
    for column, scenario in enumerate(titles, 1):
        rows = table[table["scenario"] == scenario].set_index("method")
        for method, (name, color) in METHODS.items():
            row, perfect = rows.loc[method], method == "perfect"
            fig.add_scatter(
                x=[row["worst_seed"], row["best_seed"]], y=[name, name], mode="lines",
                line={"color": color, "width": 2, "dash": "dash" if perfect else "solid"},
                opacity=0.55, hoverinfo="skip", row=1, col=column,
            )  # fmt: skip
            fig.add_scatter(
                x=[row["average_gain"]], y=[name], mode="markers", row=1, col=column,
                marker={"size": 13, "color": "#FFFFFF" if perfect else color,
                        "line": {"color": color if perfect else "#FFFFFF", "width": 2}},
                customdata=[[row["worst_seed"], row["best_seed"], row["seeds_with_a_loss"]]],
                hovertemplate=f"<b>{name}</b><br>Average %{{x:+.1%}}<br>"
                "Worst shop %{customdata[0]:+.1%}, best %{customdata[1]:+.1%}<br>"
                "Shops with a loss: %{customdata[2]:.0f} of 10<extra></extra>",
            )  # fmt: skip
        fig.add_vline(0, line={"color": PALE, "width": 1.5}, row=1, col=column)
    fig.update_layout(template="shop", height=330, margin={"t": 40, "b": 44})
    fig.update_annotations(font={"size": 16, "color": INK})
    for column, scenario in enumerate(titles, 1):  # the values, on white so no line crosses them
        gains = table[table["scenario"] == scenario].set_index("method")["average_gain"]
        for method, (name, _) in METHODS.items():
            fig.add_annotation(
                x=gains[method], y=name, text=f"<b>{gains[method]:+.1%}</b>", showarrow=False,
                yshift=19, bgcolor="#FFFFFF", borderpad=0, font={"size": LABEL, "color": INK},
                row=1, col=column,
            )  # fmt: skip
    low, high = table["worst_seed"].min(), table["best_seed"].max()
    fig.update_xaxes(
        range=[low - 0.01, high + 0.01],
        tickvals=[0, 0.05, 0.1],
        ticktext=["0%", "+5%", "+10%"],
        showgrid=True,
    )
    fig.update_xaxes(title_text="Profit compared with keeping today's prices", row=1, col=2)
    fig.update_yaxes(
        categoryorder="array", categoryarray=names[::-1], showgrid=False, ticks="",
        range=[-0.5, len(names) - 0.3], tickfont={"size": LABEL, "color": INK},
    )  # fmt: skip
    return fig


def forecast_errors(rows: list[tuple[str, float, str]], limit: float) -> go.Figure:
    """Error of each forecast (name, error, colour) and the part that is pure chance."""
    fig = go.Figure(layout={"template": "shop", "height": 300})
    names = [name for name, _, _ in rows]
    fig.add_bar(
        y=names, x=[error for _, error, _ in rows], orientation="h", width=0.5,
        marker_color=[color for _, _, color in rows],
        text=[f"<b>{error:.0%}</b>" for _, error, _ in rows], textposition="outside",
        textfont={"size": LABEL, "color": INK}, cliponaxis=False,
        hovertemplate="<b>%{y}</b><br>Error %{x:.1%}<extra></extra>",
    )  # fmt: skip
    fig.add_vline(limit, line={"color": INK, "width": 1.5, "dash": "dash"})
    fig.add_annotation(
        x=limit, y=1, yref="paper", yanchor="bottom", text=f"Noise limit <b>{limit:.0%}</b>",
        showarrow=False, font={"size": SMALL, "color": INK},
    )  # fmt: skip
    fig.update_layout(margin={"t": 30, "r": 48})
    fig.update_xaxes(range=[0, max(error for _, error, _ in rows)], tickformat=".0%", nticks=5)
    fig.update_yaxes(
        autorange="reversed",
        showgrid=False,
        ticksuffix="  ",
        tickfont={"size": LABEL, "color": INK},
    )
    return fig


def sensitivity(table: pd.DataFrame) -> go.Figure:
    """Estimated price sensitivity with its 95% range, beside the truth."""
    fig = go.Figure(layout={"template": "shop", "height": 300})
    for row in table.itertuples():
        fig.add_scatter(
            x=[row.low, row.high], y=[row.name, row.name], mode="lines", hoverinfo="skip",
            line={"color": ENGINE, "width": 2}, opacity=0.55, showlegend=False,
        )  # fmt: skip
    for column, name, marker in (
        ("estimate", "Our estimate, with its 95% range",
         {"size": 12, "color": ENGINE, "line": {"color": "#FFFFFF", "width": 2}}),
        ("true", "True value",
         {"size": 12, "color": INK, "symbol": "diamond-open", "line_width": 2}),
    ):  # fmt: skip
        fig.add_scatter(
            x=table[column],
            y=table["name"],
            mode="markers",
            name=name,
            marker=marker,
            hovertemplate="<b>%{y}</b><br>" + name.split(",")[0] + " %{x:.1f}<extra></extra>",
        )
    fig.update_layout(
        showlegend=True, margin={"t": 34},
        legend={"orientation": "h", "x": 0, "y": 1.02, "yanchor": "bottom",
                "font": {"size": SMALL, "color": INK}},
    )  # fmt: skip
    low, high = table["low"].min(), table["high"].max()
    fig.update_xaxes(range=[low - 0.15, high + 0.15], showgrid=True, nticks=6, tickformat=".0f")
    fig.update_yaxes(
        autorange="reversed",
        showgrid=False,
        ticksuffix="  ",
        tickfont={"size": LABEL, "color": INK},
    )
    return fig
