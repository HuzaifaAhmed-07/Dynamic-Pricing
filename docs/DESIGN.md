# Dashboard design brief

Build a polished dashboard that looks like a real pricing product used by a shop owner, not a
student demo. Streamlit and Plotly. It will be shown on a projector in a 5-minute viva demo.

## Pages, in a shop owner's order

### 1. This week's prices (home)
- Opens with the decision: "X prices to change, Y to hold", and the expected gain in %.
- One clean table: product, category, current price, suggested price, change with an up or down
  arrow, competitor price, expected gain, short reason.
- Filters in one row: category, raise / cut / hold, search. Selecting a row opens that product.
- CSV download.

### 2. Product
- A product picker, then the main feature of the app: a large profit curve. Show the allowed
  price range as a shaded band, and label the current, suggested and competitor prices on it.
- Beside it, one plain sentence that explains the advice.
- Sliders for minimum margin, competitor gap and maximum change. The curve and advice update at
  once.
- A switch: "Aim for profit" (default) or "Aim for revenue". When revenue is chosen, show what
  happens to profit. Product 04760, the AULA F75 keyboard, is the demo example.
- Below: weekly sales, price history and next week's forecast.
- Two competitor prices, clearly separate: the simulated one used for the advice (to 30 Nov) and
  the scraped one with its own date.

### 3. Does it work?
- Our engine against cost-plus, Random Forest and perfect knowledge in scenarios A, B and C.
- Forecast error with the noise limit.
- Price sensitivity against the truth, with intervals.
- State clearly that cost-plus wins in A and C, that B and C were designed after the first result,
  and that one target was missed (0.547 against 0.5).

### 4. How it works
- The pipeline in 5 steps.
- A messy POS sample beside its cleaned version, and the cleaning scores.
- What is real, measured or assumed.

## Look
- Light theme. White surfaces, page #F5F7FA, text #14213D, secondary text #52607A, lines #DCE2EB.
- Each colour has one meaning everywhere:
  - our engine and suggested price: #2459C4
  - cost-plus: #D9730D
  - Random Forest: #12866F
  - current price: dark grey
  - perfect knowledge: dashed dark line
- Raise, cut and hold use an icon and a word, never colour alone.
- One font, Archivo, stored locally so it works offline. Aligned digits in tables. Body text at
  least 16px, chart text at least 14px.
- One main thing per page, generous spacing, few borders. No gradients, emojis, shadows on
  everything, or rows of identical cards.
- Set colours, fonts and corners in `.streamlit/config.toml`. Keep custom CSS small. Hide
  Streamlit's menu, footer and deploy button.

## Charts
- One shared Plotly template. Thin lines, light grid, no chart border, no toolbar.
- Never two y-axes. Label lines directly where possible.
- Each title states the finding, for example "Boosting beats the 4-week average on unseen weeks".
- Hover text shows Rs. and % properly formatted.

## Words
- Plain English for a shopkeeper. "Price sensitivity" first, with "elasticity" in brackets once.
- No code names such as sku_id. Explain any error measure the first time it appears.
- Prices as Rs. 12,450. Expected gains in %. Note once that rupee profits run about 9% high.

## Behaviour
- All numbers and advice come from `src/pricing/service.py` and files in `reports/`. No pricing
  rules inside the dashboard and no training. Only the "Does it work?" page may show results
  that were scored against the truth, and only from `reports/`, never from `data/truth/`.
- Pages load in under 2 seconds, with caching.
- Friendly messages for empty filters and products on HOLD. RAM explains the supply price shock.
- Footer: "Sales data is simulated. Current competitor prices are scraped from public store pages."
- One command to start. Works without internet once installed.

## How to work
1. Build the theme, the chart template and the Product page first. Take screenshots at 1366x768
   and 1920x1080, then stop and show me.
2. After my approval, build the other three pages in the same style.
3. Screenshot every page and criticise it as a strict designer: cut-off text, crowding, weak
   contrast, uneven alignment, default Streamlit look. Fix the problems and repeat once.
4. Test every filter, slider and product, including HOLD products. Check the displayed numbers
   against the files in `reports/`.

## Changes after the first review (29 Dec 2026)
Where these differ from the text above, these win.
- Product search: one box, "Search or choose a product", empty after each choice so a click lets you type at
  once. The chosen product is the heading below it.
- Revenue mode: if profit falls, the panel starts with "Not recommended: profit falls X%", a warning icon and
  a "Back to profit" button. Red is used only for this warning.
- Profit mode shows the profit curve alone. Both modes are zoomed to the allowed prices plus a small margin,
  and the best allowed price is marked. A competitor outside the zoom is named at the edge with an arrow.
- The project name, "Dynamic Pricing Engine", is at the left of the menu, in line with the page.
- "Allowed prices" is written at the top inside the band. Sliders show their lowest and highest value.
