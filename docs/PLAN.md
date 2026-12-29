# Project plan

**Goal:** for a gaming accessories shop, turn messy sales exports and competitor prices into a
7-day demand forecast, a price elasticity estimate, and a recommended price per product that
respects business limits. Deliver it as a tested pipeline, API, dashboard and one-page results.
Docker only if everything else is done.

## 1. What changes from the submitted proposal

| Proposal | Now | Why |
|---|---|---|
| "Real-world" POS data | Simulated POS data, calibrated on real Pakistani orders and real current prices, with real-style mess and a sealed answer key | The shop declined. The report must say this |
| Maximise revenue | Maximise **profit** by default, revenue as an option | See finding 1 |
| Random Forest predicts demand at every candidate price | Forecast model for the base level, plus a separate elasticity model for the price effect. Random Forest stays as a benchmark | See finding 2 |
| Remove out-of-stock periods because of "omitted variable bias" | Flag and exclude them because sales are **censored** | On those days sales show stock, not demand |
| Scrape external e-commerce listings | Scrape 2 to 3 real Pakistani gaming stores daily from today. Saved copies of their pages are the backup for the demo | Real prices make the data believable. Past prices cannot be scraped, so they are simulated |
| "Production-ready" | "Containerised prototype" | An accurate claim is easier to defend |
| General e-commerce | One niche: gaming accessories | The same models are sold by several shops, so prices can be compared directly |
| Four member slots | Three members | Correct the title page |

### Findings from a quick prototype
A throwaway simulation (120 SKUs, 730 days, 3 random seeds, about 70,000 units, prices allowed
to move up to 15%) gave these results. Use them for guidance only
and measure everything again on the real build.

**Scope change, 28 Dec 2026:** the shop now has 60 SKUs and 18 items a day, about 13,000 units. That
is about one fifth of the prototype's sales, so expect **more noise** than the error figures below.
A rough estimate of the noise limit is 54% per product per week and over 100% per day.

1. **Maximising revenue is the wrong target.** In an earlier run at a larger shop's volume, it
   pushed 100% of products to the lowest allowed price and *reduced* profit by 5% to 10%, even
   with perfect knowledge of demand. When demand is elastic, a cheaper price always brings more
   revenue, so the answer is always "cut".
2. **The original Random Forest sweep lost money.** Its price choices changed true profit by
   -3.3%, -0.8% and -0.5%. Forecast plus separate elasticity gained +2.9%, +2.8% and +4.2%.
   The best possible was +3.2%, +3.6% and +4.4%. Forecast accuracy was almost the same for
   both, so **good accuracy does not prove good pricing**. This is the main story of the project.
   Caution: that prototype's demand formula suited the winning method. `DATA_SPEC.md` adds
   complications so that the final comparison is fairer.
3. **Daily sales per product are mostly noise in a niche shop.** Even the true model had about
   88% daily error (WAPE), our models about 91% and a 28-day average about 94%. Per product per
   week, the models' error was about 41%. **Use weekly error as the headline** and always show
   the noise limit beside it.
4. **Expect small gains.** A result of 1% to 4% more profit is believable. If you see 20%,
   look for a bug.

## 2. Architecture

```
1. INPUTS     gaming stores -> scraper -> matched products and current prices --+
              Kaggle orders -> calibration (demand patterns) -------------------+
                                                                                v
2. SIMULATE   simulator -> messy files in data/raw      (answer key sealed in data/truth)
                                 |
3. PIPELINE   cleaning -> SKU-day table -> features -> forecast model ----+
                                                    -> elasticity model --+
                                                                          v
4. DECIDE     price optimiser -> API -> dashboard

5. CHECK      evaluation compares stages 2, 3 and 4 with data/truth
```

Packages under `src/pricing/`: `scrape`, `calibrate`, `simulate`, `clean`, `features`, `models`, `optimize` and `evaluate`,
plus `service.py`, `api.py` and `cli.py`. The API and dashboard only load saved outputs; they
never train.

## 3. Schedule

| When | Phases | You should have |
|---|---|---|
| Sun 27 Dec, afternoon and evening | 0, 1A, 1B | Repo, first real price snapshot, calibration, messy dataset |
| Mon 28 Dec, morning | 2 | Scored cleaning pipeline |
| Mon 28 Dec, afternoon and evening | 3, 4 | Features, forecasts, elasticity |
| Tue 29 Dec | 5, 6, 7 | Optimiser, API, dashboard |
| Wed 30 Dec, until 5 pm | 8 | Kaggle real-data check, README, one-page results. **Code freeze at 5 pm** |
| Wed 30 Dec, evening | 9 | Viva practice. No new features |
| Thu 31 Dec, morning | | **Viva** |

There is no submission, only the viva. Docker is built only if everything else is done.

**If you fall behind, cut in this order:** dashboard extras, JunaidTech in the scraper,
Docker polish, API extras. **Never cut** calibration, the realism test, data mess, cleaning score, time-based
validation, model comparison or the statement that data is simulated.

**Two working stores are enough** to pass the gate. Add JunaidTech once both work.

## 4. Phases

A phase is finished only when its gate passes.

### Phase 0: Setup
Build: `git init`, `uv` project on Python 3.11, folder structure, config files, `pytest`, `ruff`,
`.gitignore`, CLI skeleton, `docs/PROGRESS.md`, and the test for rule 1 (truth is sealed).
**Gate:** tests and lint pass, `cli --help` works, first commit made.

### Phase 1A: Real prices and calibration
**Scraper**
- Categories: mouse pads, mice, controllers, RAM, USB drives, keyboards, headsets and fans, from
  each store where they exist.
- One adapter per store using `requests` and BeautifulSoup. Build in this order.
- **1. Techarc** (`techarc.pk`): plain numbered pages, for example `/mouse/page/2/?per_page=25`.
  Also `/keyboards/`, `/mouse-pads-mats/`, `/audio-video-devices/headsets/`, `/controllers/`.
  Shows sale and old price. Shoppers see no stock label, but each product has a hidden stock tag,
  which we record. If Techarc keeps timing out, save the other stores and retry it later.
- **2. TechMatched** (`techmatched.pk`): numbered pages, for example
  `/product-category/gaming-peripherals/gaming-mouse/page/2/`, 12 products each. Shows stock status and sale price.
- Take the missing category addresses (RAM, USB drives, fans) from each store's own menu.
- **3. JunaidTech** (`junaidtech.pk`), after 1 and 2 work. Listing pages show only 15 products;
  "Load More" calls a private API on another domain (`frontapi.mywebx.pk`). **Do not use that
  API**: it is undocumented and can change. Use this route instead:
  1. Download `https://www.junaidtech.pk/sitemap.xml` once and keep the `/product/` links.
  2. Match link text against the models already found in stores 1 and 2. Keep at most 100.
  3. Fetch only those product pages once a day. They show price, stock, brand and part number.
  The chosen links are saved in `data/reference/junaidtech_links.json` and reused every day, so
  prices can be compared from day to day.
  At 3 seconds each, 100 pages take about 5 minutes. Links in the sitemap may be dead: skip 404s.
- **4. CZone** (`czone.com.pk`), backup if another store fails. Its listings also load more items
  dynamically, but brand pages such as `/mouse-attack-shark-pakistan-pt.702.aspx` and its
  sitemap give another way in. Same product-page method as JunaidTech.
- **Do not use:** Daraz (catalogue pages disallowed), PakLap (all `?` URLs disallowed), Zestro
  and PakByte (restrictions on automated use).
- The scraper is an ordinary Python script. Claude writes and fixes it, but must not read the
  pages itself every day.
- First task: fetch **one** listing page from store 1 and store 2 with `requests` and print 5
  products. **Stop and show them before building the adapters.** If a store answers 403 or a challenge page, do not work around it. Use another store.
- Match the same model across stores by brand and model code (such as `M711`), then fuzzy name.
  Treat colour variants as one model, but never mix versions: `Haste 2`, `Haste 2 Core` and
  `Haste 2 Pro` are different products. Raw files keep every colour's own price; only the matched
  table uses the lowest.
- Before writing each adapter: read the store's robots.txt and terms page. If either forbids
  automated collection, drop that store and choose another.
- Collect only product name, brand, price, stock, URL and time. At most 1 request every 3
  seconds, once a day, with a clear user agent. Listing pages only, plus up to 100 product pages
  for stores 3 and 4. No login. If blocked, stop.
- **Track completion per store.** Save a store's file only when all its pages finish. A failed store
  saves nothing and can be retried the same day; finished stores are not fetched again. A block
  (403 or challenge page) is not retried.
- Drop a model if its highest store price is over 1.7 times the lowest. Skip used, open box and
  refurbished products. Keep raw files unchanged and log every drop in
  `reports/dropped_products.csv`.
- Record how many stores sell each model (`n_stores`). One competitor price is enough for a SKU.
- Save a small set of HTML pages as test fixtures and as the demo backup. Keep them out of any
  public repo.

**Calibration**
- If the Kaggle file is missing from `data/reference/`, stop and ask me for it. Never invent
  calibration values.
- Load the file, clean it, keep the Computing category, measure as described in section 0 of the
  spec, and write `config/calibration.yaml`
  with the statistics in section 0 of the spec.

**Gate:** at least 300 real products saved from 2 stores; at least 25 models found in
at least 2 stores, with 20 of them checked by hand; every calibration value has a source and row count; the
scraper runs again tomorrow with one command. **Run it once every day until the viva.**

### Phase 1B: Simulated dataset
Build everything in `docs/DATA_SPEC.md`: world simulator, shop operations, exporter, then
corrupter. Produce `reports/data_card.md` with row counts, date range and mess rates.
**Gate:** the checks in section 5 of the spec pass, and **you have opened two POS files and
approved them**. Then freeze the simulator with `git tag data-frozen`.

### Phase 2: Cleaning
Build:
- Readers for both POS layouts, online orders, stock, purchases and competitor files.
- Small, separate, logged steps: junk rows, types and currency, dates and time zones,
  duplicates, voids, returns, typos, item matching, bill discounts, online order status.
- Item matching by code first, then fuzzy name match (`rapidfuzz`) with a score limit.
  Uncertain matches go to `reports/unmatched_items.csv`; never guess.
- A complete table with one row per SKU per day, and a status: `open`, `stockout`, `closed`
  or `missing_export`.

Definitions: online demand counts when ordered, unless cancelled as a test or duplicate;
refused COD orders are subtracted from realised revenue, not from demand. The model price is
the **listed rate**, carried forward on days with no sales, because average paid price changes
with who bargained that day.

**Gate, scored against truth:** total units within 1%, item matching at least 97% correct,
exact duplicates all removed, wrongly deleted genuine rows below 0.5%, stock-out detection
precision and recall reported. `MISC ITEM` units are reported separately as unrecoverable.

### Phase 3: Exploration and features
**Design fixed on 29 Dec 2026, before any model was run.**

1. **One row per SKU and week; forecast next week.** Weeks run Tuesday to Monday, so that the last one
   ends on 30 Nov 2026: 104 full weeks. The forecast is made at the end of the day before the week.
   - Lags and averages use full past weeks only.
   - `available_days` counts the days on which sales show demand. Not available: closed, missing
     export, no stock all day, and untrusted stock count. A day on which stock ran out *during* the day
     stays available: leaving out those days would remove mostly good selling days.
   - Units are summed over available days, and models adjust for the number of days.
   - Weeks with fewer than 4 available days are left out as targets. Report how many.
2. **Forecast price: the last price known on the forecast day.** Nothing from inside the target week is
   used. The listed price is only seen when something sells, so a price from inside the week would tell
   the model that there was a sale. For the same reason `price_seen` is never a feature.
3. **Elasticity price: a separate column, `price_elasticity`.** In weeks with a sale it is the listed
   price. In weeks without one it is the midpoint of the last and the next seen log price. It never
   enters the forecast features, and training rows never use a price from the test period.
   - Reason: a separate simulation, outside this repo, gave an average elasticity error of 0.35 for the
     midpoint, 0.41 for carry-forward and 0.58 when uncertain weeks are dropped. Guidance only: these
     numbers must not appear in the report.

Build: `features.py`, the leakage test and one notebook with at most 6 charts, which leave out the test
period.
- Sales history: units per available day 1, 2 and 4 weeks ago; averages over 4 and 13 weeks.
- Calendar: month, August-September, sale weeks, salary days, days to and from Eid, Ramadan, wedding
  season, planned open days.
- Price: price against the SKU's own normal price, price against the cheapest and median
  competitor, days since last price change.
- Product: category, unit cost, age.

Past "normal price" must use only past data. Competitor prices are carried forward for at most
7 days. Days that are not available are treated as missing in averages, never as zero.
**Gate:** a leakage test passes: changing all sales after day T leaves features for days up to
T+7 unchanged. T is the forecast day, the last day before a week.

### Phase 4: Forecast and elasticity models
**A. Forecast (next week)**
- Baselines: last week's sales, average of the last 4 weeks (28 days).
- Random Forest (from the proposal) and gradient boosting (`HistGradientBoostingRegressor`,
  Poisson loss, demand forced not to rise with price).
- Expanding-window validation with 4 folds. The final 9 weeks (from 29 Sep 2026, which covers the
  final 60 days) stay untouched until the end.
- Metrics: WAPE per week, bias, results by category and by sales volume. Avoid
  MAPE because it fails when sales are zero.

**B. Elasticity**
- Poisson regression per category: SKU effects, log price, log competitor price,
  August-September, sale weeks and Eid weeks, adjusted for available days. Cluster standard errors by SKU.
- **Leave RAM out**: its price moved with one supply shock (`excluded_categories` in
  `config/settings.yaml`). RAM sales are still forecast, and their error is shown separately.
- Pull noisy SKU estimates towards the category mean.
- Compare four versions: naive (price only), controlled with each price, and the slope implied by the Random
  Forest. This shows the pre-Eid trap.
- Use `price_elasticity`. Report the controlled version with the carry-forward price
  (`price_carry_forward`) beside it for comparison. The choice was made in Phase 3 and does not change.

**Gate:** gradient boosting or Random Forest beats the 28-day average in all 4 folds; the noise
limit is shown next to it; the average error of category elasticities is at most 0.5; every
estimate has a 95% interval. Save models, metadata and metrics together.

### Phase 5: Price optimiser
**Choices fixed on 29 Dec 2026, after Phase 4 and before any optimiser was run.**
- The optimiser uses the **midpoint elasticities** (`controlled_midpoint`), although their average error
  missed the Phase 4 limit (0.547 against 0.5).
- **One elasticity per category**, not per product. It matches the HOLD rule below, and the carry-forward
  check exists only per category.
- A run with the carry-forward elasticities is reported as a **sensitivity check only**. It never replaces
  the main result, whichever is better.
- **HOLD** if any of these is true: the 95% interval of the category's elasticity reaches above -1; the
  product has fewer than 10 seen price changes; the expected gain is under 0.5%; the product is RAM; or
  no price satisfies all limits. This also holds when the current price is outside a limit: it is moved
  back inside only if that is expected to gain at least 0.5%.
- **Success** is true profit compared with keeping current prices, both on the frozen dataset and on
  average over 10 other seeds.
- **Test:** each product in each of the final 9 weeks is a separate decision that starts from the last
  price known on the forecast day. All methods share the same limits. True profit uses expected units
  from the simulator's own formula and ignores stock-outs for every method.
- The forecast bias found in the final 9 weeks is **not corrected**. Gains are shown as percentages first
  and in rupees second.
- No rule changes after true profit has been seen.

Demand at a new price = forecast at current price x (new price / current price)^elasticity.
Search a price grid for the highest (price - cost) x demand x delivered share, where delivered
share is the part of orders not cancelled or returned (estimated per channel). Subject to:
- minimum margin (default 10%);
- no price cut when stock covers less than 7 days of forecast demand;
- maximum gap from the median competitor (default 15%); with one competitor, use that price; with
  none, skip this limit and say so;
- maximum change per update (default 10%);
- the price range seen in history, so we never extrapolate;
- local rounding (to Rs. 10, or Rs. 50 above Rs. 5,000).

Return the price, expected change, which limits were active and a plain reason. Return **HOLD**
in the cases fixed above.
RAM always returns HOLD with the reason "supply price shock".

Evaluate against truth: keep current price, cost plus fixed markup, Random Forest sweep, our
engine, our engine with carry-forward elasticities (sensitivity check only), and perfect knowledge. Every method keeps RAM at its current price. Report profit, revenue and share of prices at a limit. Repeat
over 10 seeds in a separate folder without changing the frozen dataset.
**Gate:** no limit is ever violated (property test on random inputs); mean true profit is above
"keep current price". Report the share of the possible gain captured, whatever it is.

### Phase 6: API
- FastAPI: `GET /health`, `GET /products`, `POST /forecast`, `GET /elasticity/{sku}`,
  `POST /optimize`. Pydantic validation, useful 404 and 422 errors, saved outputs loaded once.
- Loading saved outputs and re-running the optimiser with new limits live in one shared module,
  `src/pricing/service.py`. The API and the dashboard both use it, so they never give different answers.
- `GET /competitors/{sku}` returns the latest scraped prices with their date.
- Simulated sales end on 30 Nov 2026 and scraped prices start on 27 Dec 2026. Recommendations use
  the last simulated date. Show scraped prices beside them with their own date; never merge the two.
**Gate:** API tests pass, including bad input. Scraper tests pass on the saved pages, including
a missing price and an out-of-stock product.

### Phase 7: Dashboard
Streamlit and Plotly. **`docs/DESIGN.md` is the source of truth** for pages, look, words and behaviour; it
replaced the first page list of this plan on 29 Dec 2026. In short, four pages in a shop owner's order:
1. **This week's prices:** how many prices to change and to hold, one table with reasons, filters, download.
2. **Product:** profit curve with the allowed prices, the advice, sliders for three limits, a switch between
   profit and revenue, sales, price history, forecast, and simulated and scraped competitor prices.
3. **Does it work?** Scenarios A, B and C, forecast error with the noise limit, price sensitivity against the
   truth, and what did not work.
4. **How it works:** the pipeline, messy against clean data, cleaning scores, and what is real or assumed.

- Dropped from the first page list, because the design has no place for them: shop totals of revenue and
  profit, stock-out days and margin warnings.
- All numbers come from `src/pricing/service.py` and `reports/`. Results scored against the truth appear on
  "Does it work?" and, for the cleaning scores, on "How it works": from `reports/`, never from `data/truth/`.
- `dashboard/views/evidence.py` is the one app file that may read `reports/elasticity_scores.csv`, which holds
  true elasticities. The rule 1 test allows that file and that report only.
- Theme and Product page first, then stop for the owner's approval.

The footer says the data is simulated.
**Gate:** every page opens without errors and changing a limit updates the recommendation.

### Phase 8: Real-data check, README and one-page results
- Only if everything else is done: `docker compose up` starts the API and dashboard with data already
  prepared.
- README: what it is, a screenshot, quick start, results, limitations.
- One-page results: problem, data, cleaning scores, method, results and limits. Take every number from
  `reports/`.
- Real-data check: run the forecast and elasticity code on the Kaggle orders themselves, for SKUs
  with enough sales and at least 3 different prices. Report the result even if it is weak:
  promotions are mixed with price there, so the elasticity cannot be fully trusted.
  **Rules fixed on 29 Dec 2026** after counting products and prices only, before any model was run on these
  orders. Settings are in `config/real_data.yaml`.
  - All categories, not only Computing: Computing has only 24 products that qualify, too few for estimates.
  - A product qualifies with 30 order lines, 3 prices and 8 weeks with orders, and a highest price at most 3
    times the lowest. For the forecast only orders **before** the forecast week count.
  - Same feature, forecast and elasticity code, folds, tried settings and final 9 weeks as Phases 3 and 4.
  - The orders have no stock, cost or competitor prices. A day without orders counts as zero demand while the
    product sold in the last 13 weeks. Sale days are found from the orders, so they are a control for
    elasticity but never a forecast feature.
  - No answer key exists: elasticities are judged by sign, size and interval only. **Run once and reported
    whatever it shows.**
- Wrong-assumption check. **Designed on 29 Dec 2026, after seeing the Phase 5 result** (cost plus markup beat
  our engine) and before B and C were run. Settings are in `config/scenarios.yaml`.
  - **A. Current simulator:** the Phase 5 result, for reference. Not run again.
  - **B. Wrong markups:** each category's usual markup (price / cost) is multiplied by 1 + a random error, sd
    15%, limited to 30%, drawn once per category and seed. The cost moves and prices stay at market level,
    so margin no longer follows 1 / |elasticity|.
  - **C. Straight-line demand:** units = level x (1 + e x (price / market price - 1)), never below 1% of the
    level, instead of (price / market price)^e. Costs and markups as in A.
  - Same 10 seeds, methods, limits, HOLD rules and model settings as Phase 5. All other random draws of a
    seed stay the same, so scenarios can be compared seed by seed. Data go to a separate folder.
  - Reported per method: average, worst and best seed and the number of seeds with a loss; and in how many
    seeds our engine beats cost plus and the Random Forest sweep.
  - Change made during the run, before any result of B or C was seen: in C, seed 6 has a product whose demand
    is too low for 3 to 6 stock-outs, and the simulator stopped. In B and C only, such a product now keeps
    the attempt closest to that number. Seeds that had finished are not affected.
  - **B and C are run once and reported whatever they show. Nothing is tuned afterwards.**
  - Known before running: in B, a large negative error can bring cost close to the price, and the shop never
    lists below 1.02 x cost, so such a category may have few price changes. In C the line has slope e at the
    market price, so the markup 1 / |e| is still the best one there and cost plus keeps its advantage. C
    tests our engine's demand formula, not the luck of cost plus.
**Gate:** a fresh clone runs using only the README, and each number in the one-page results matches a file
in `reports/`.

### Phase 9: Viva
- A 5-minute demo: messy CSV, cleaning score, model comparison, one product's profit curve, one
  HOLD case, API call.
- Screen-record the demo in case something fails.
- Everyone in the group practises these questions:
  1. Why not maximise revenue?
  2. Why is a random train/test split wrong here?
  3. Why are stock-out days not zero demand?
  4. Why did the naive elasticity come out wrong?
  5. Why does the best forecaster not always give the best prices?
  6. Which parts of the data are real, measured and assumed?
  7. How do you know two stores are selling the same product?

## 5. Main risks

| Risk | Response |
|---|---|
| Instructor requires real data | Ask today. If refused, use the Kaggle orders as the main dataset and drop the cost-based parts |
| A store blocks the scraper or changes its page | Use saved pages, switch to another store. Never bypass a block |
| Too few real SKUs sell at our volume | Compare at category-day level and say so (`DATA_SPEC.md`, section 0) |
| Small categories give noisy elasticities | Show intervals, return HOLD when evidence is weak, report it honestly |
| Phase 1B grows too large | Limit it to Sunday. Finish all file types before adding rare errors |
| Examiner calls the study circular | Real calibration, held-out realism test, sealed truth, frozen simulator, wrong-assumption check |
| Results look weak | Show baselines, noise limit and perfect-knowledge limit side by side |
| Laptop fails | Push to a private GitHub repo after every phase |

## 6. Limitations to state in the report

1. Sales are simulated. The project shows that the method works, not that it would raise a real
   shop's profit. That would need a live price trial.
2. We wrote both the simulator and the model. Section 5 lists how we reduce this problem; it is
   not fully removed.
3. Only a few days of real competitor prices exist, so real price changes cannot be studied.
4. Competitors do not react to our prices. Some products have only one competitor price.
   RAM is forecast but not priced, because its supply shock hides the effect of price.
5. Products are priced one at a time. Substitutes and bundles (mouse with mouse pad) are ignored.
6. Elasticity is constant over time. New products with few price changes get HOLD.
7. This is a prototype: no login, monitoring, automatic retraining or live POS link.
