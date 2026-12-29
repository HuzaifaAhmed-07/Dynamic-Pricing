"""Formatting, small pieces of HTML and the little CSS that the theme file cannot express."""

from html import escape

import streamlit as st

from pricing import service

FOOTER = f"Dynamic Pricing Engine. {service.DATA_NOTE}"
CATEGORIES = {
    "mouse_pads": "Mouse pads", "mice": "Mice", "headsets": "Headsets", "keyboards": "Keyboards",
    "usb_drives": "USB drives", "controllers": "Controllers", "fans": "Fans", "ram": "RAM",
}  # fmt: skip
STORES = {"junaidtech": "JunaidTech", "techarc": "TechArc", "techmatched": "TechMatched"}

NAME = "Dynamic Pricing Engine"

CSS = """
<style>
[data-testid="stHeader"], [data-testid="stStatusWidget"], [data-testid="stDecoration"], footer
  {display: none;}
.block-container {max-width: 1920px; padding: 1.25rem 2.5rem 2rem;}
[data-testid="stWidgetLabel"] p, [data-testid="stMarkdownContainer"] p,
[data-testid="stSelectbox"] div, [data-testid="stSelectbox"] input, .stTextInput input,
[data-testid="stSliderThumbValue"], [data-testid="stSliderTickBar"] *,
[data-testid="stSelectboxVirtualDropdown"] *
  {font-size: 1rem !important;}
[data-testid="stSliderTickBar"] {opacity: 1 !important; visibility: visible !important;}
[class*="st-key-card"] {background: #FFFFFF; border-radius: 8px; padding: 1.25rem 1.5rem;}
.st-key-header {margin-bottom: 1.25rem; border-bottom: 1px solid #DCE2EB; padding-bottom: .75rem;}
.st-key-search [data-baseweb="select"] > div {min-height: 3rem; border-color: #8592A8;}
.st-key-card_curve [data-testid="stPlotlyChart"] {min-height: 350px;}
.st-key-price_history [data-testid="stPlotlyChart"] {min-height: 260px;}

.brand {font-size: 1.375rem; font-weight: 700; margin: 0 1.5rem 0 0; white-space: nowrap;}
.headline {font-size: 2rem; font-weight: 650; margin: 0; line-height: 1.2;}
.muted {color: #52607A; font-size: 1rem; margin: 0; line-height: 1.5;}
.title {font-size: 1.25rem; font-weight: 600; margin: 0; line-height: 1.35;}
.gain {font-size: 1.25rem; font-weight: 600; margin: 0;}
.sentence {font-size: 1rem; margin: 0; line-height: 1.5; max-width: 60rem;}
.warning {background: #FDECEA; color: #A3190F; border-radius: 8px; padding: .75rem 1rem;
  font-size: 1.125rem; font-weight: 650; line-height: 1.45; margin: 0; display: flex; gap: .5rem;}
.warning::before {flex: none; height: 1.625rem; content: url("data:image/svg+xml,%3Csvg \
xmlns='http://www.w3.org/2000/svg' width='26' height='26' viewBox='0 0 24 24' fill='none' \
stroke='%23A3190F' stroke-width='2.2' stroke-linejoin='round' stroke-linecap='round'%3E%3Cpath \
d='M12 3 2 21h20L12 3zM12 10v5M12 18v.01'/%3E%3C/svg%3E");}

.table {width: 100%; border-collapse: collapse; font-size: 1rem; line-height: 1.4;
  font-variant-numeric: tabular-nums;}
.table th {text-align: left; font-weight: 600; color: #52607A; padding: .5rem .75rem .5rem 0;
  border: 0; border-bottom: 1px solid #B4BCCB; vertical-align: bottom;}
.table td {padding: .625rem .75rem .625rem 0; border: 0; border-bottom: 1px solid #DCE2EB;
  vertical-align: top;}
.table tr:last-child td {border-bottom: 0;}
.table .number {text-align: right; white-space: nowrap; padding-right: 1.5rem;}
.table .strong {font-weight: 600;}
.table .nowrap {white-space: nowrap;}
.table th:last-child, .table td:last-child {padding-right: 0;}
.table small {font-size: 1rem; color: #52607A;}
.table a {color: #2459C4;}
.table mark {background: #FDE9D3; color: #14213D; border-radius: 3px; padding: 0 .25rem;}
.rows tbody tr {position: relative;}
.rows tbody tr:hover {background: #F5F7FA;}
.rows a::after {content: ""; position: absolute; inset: 0;}  /* the whole row opens the product */

.steps {display: grid; grid-template-columns: repeat(5, 1fr); gap: 2rem;
  margin: 0 !important; padding: 0 !important;
  list-style: none; counter-reset: step;}
.steps li {counter-increment: step; font-size: 1rem; line-height: 1.5; margin: 0 !important;}
.steps li::before {content: counter(step); display: block; font-size: 1.5rem; font-weight: 700;
  color: #52607A; border-top: 2px solid #14213D; padding-top: .5rem;}
.steps b {display: block; font-size: 1.125rem;}
.page-footer {color: #52607A; font-size: 1rem; margin-top: 1rem;}
</style>
"""


def rupees(amount: float | None) -> str:
    return "not known" if amount is None else f"Rs. {amount:,.0f}"


def percent(share: float, digits: int = 1) -> str:
    """Signed, with a real minus sign, and never "-0.0%"."""
    text = f"{share:+.{digits}%}"
    if float(text.rstrip("%")) == 0:
        return text[1:]
    return text.replace("-", "\u2212")


def day(date) -> str:
    return f"{date.day} {date:%b %Y}"


def action_of(advice: dict) -> tuple[str, str]:
    """Icon and word: never colour alone."""
    if advice["action"] == "HOLD":
        return "■", "Hold"
    return ("▲", "Raise") if advice["price_change"] > 0 else ("▼", "Cut")


def product_label(row: dict) -> str:
    """Everything a product can be searched by: brand and name, category and code."""
    return f"{row['name']}  ·  {CATEGORIES[row['category']]}  ·  {row['sku']}"


def html(text: str, style: str = "muted") -> None:
    """One paragraph. The text is escaped."""
    st.html(f'<p class="{style}">{escape(text)}</p>')


def warning(text: str) -> None:
    st.html(f'<p class="warning" role="alert">{escape(text)}</p>')


def card(name: str):
    """A white surface. Cards in one row have the same height."""
    return st.container(key=f"card_{name}", height="stretch", gap="small")


def chart(figure, key: str, height: str = "content") -> None:
    config = {"displayModeBar": False, "scrollZoom": False, "doubleClick": False}
    st.plotly_chart(figure, config=config, theme=None, key=key, height=height)


def link(text: str, url: str, new_tab: bool = True) -> str:
    target = '_blank" rel="noopener' if new_tab else "_self"
    return f'<a href="{escape(url)}" target="{target}">{escape(text)}</a>'


def table(
    rows: list[list[str]],
    header: list[str] | None = None,
    styles: list[str] | None = None,
    name: str = "",
) -> None:
    """A plain table. Cells are HTML, so the caller escapes them. `styles` has one per column.

    A row with a single cell spans the whole table.
    """
    styles = styles or [""] * max(map(len, rows))

    def line(cells: list[str], tag: str) -> str:
        if len(cells) == 1:
            return f'<{tag} colspan="{len(styles)}">{cells[0]}</{tag}>'
        pairs = zip(cells, styles, strict=True)
        return "".join(f'<{tag} class="{style}">{cell}</{tag}>' for cell, style in pairs)

    head = f"<thead><tr>{line(header, 'th')}</tr></thead>" if header else ""
    body = "".join(f"<tr>{line(row, 'td')}</tr>" for row in rows)
    st.html(f'<table class="table {name}">{head}<tbody>{body}</tbody></table>')
