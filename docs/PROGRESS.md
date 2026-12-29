# Progress

| Phase | Status | Gate |
|---|---|---|
| 0 Setup | Done, 28 Dec 2026 | Passed |
| 1A Real prices and calibration | Done, 28 Dec 2026 | Passed |
| 1B Simulated dataset | Done, 29 Dec 2026 | Passed; dataset frozen, tag `data-frozen` |
| 2 Cleaning | Done, 29 Dec 2026 | Passed |
| 3 Exploration and features | Done, 29 Dec 2026 | Passed |
| 4 Forecast and elasticity | Done, 29 Dec 2026 | 3 of 4 checks passed; **elasticity error failed: 0.547, limit 0.5** (accepted) |
| 5 Price optimiser | Done, 29 Dec 2026 | Passed; cost plus markup beats our engine, see below |
| 6 API | Done, 29 Dec 2026 | Passed |
| 7 Dashboard | | |
| 8 Real-data check, README, one-page results | Wrong-assumption and real-data checks done, 29 Dec 2026; README and one-page results open | |
| 9 Viva | | |

**Deadline:** there is no submission, only a viva on Thursday morning, 31 Dec 2026. Tue 29 Dec: phases 6 and 7.
Wed 30 Dec: Kaggle real-data check, README, one-page results, code freeze at 5 pm, then viva practice. Docker
only if everything else is done.

## Phase 0: Setup
**Built:** `uv` project on Python 3.11, package folders, `config/settings.yaml`,
`config/calendar.yaml`, CLI with all nine commands, and tests for config, CLI and rule 1.

**Decisions**
- The path of the answer key is defined only in `pricing/simulate/truth.py`.
- `cli.py` may import `simulate` and `evaluate` to launch them, but may not mention truth.
- Commands that are not built print their phase and exit with code 1. `all` runs nothing until
  every step exists.
- Everything in `data/` is ignored by git.

**Known limits**
- The rule 1 test scans source code. It catches mistakes, not a deliberately disguised path.
- Outside `simulate` and `evaluate`, code cannot use the word "truth" even in display text.
  Write "answer key" instead.

**Notes for later phases**
- 1B: the simulator's true parameters are in `config/simulator.yaml`. The rule 1 test stops other
  code from reading it.
- 4: metrics shared with training, such as WAPE, must live in `models`, not `evaluate`.
- `*.html` is ignored everywhere, so saved store pages cannot be committed by accident.

## Phase 1A: Real prices and calibration (28 Dec 2026)

### Decisions
- Shop is now 60 SKUs in 8 categories and 18 items a day. RAM is forecast but never priced.
- The eighth category is PC cooling fans. SKU counts, unit shares, the RAM elasticity (-4.0) and the
  USB drive cost rise (1.3 times) were proposed by Claude and accepted. All are marked assumed.
- Match gate lowered from 40 to 25 models found in at least 2 stores, because of the smaller range.
- Calibration uses Computing only, with sale spikes measured separately.
- Colours: raw files keep each colour's price, the matched table uses the lowest.
- JunaidTech: the same 100 product pages every day, listed in
  `data/reference/junaidtech_links.json`. Its private API is never used.
- Volume-matched realism test written into `DATA_SPEC.md` before any simulation.

### Built
- `scrape`: polite downloader, one adapter per store, per-store completion, model matching.
  Run `uv run python -m pricing.cli scrape` once a day. Finished stores are not visited again.
- `calibrate`: 16 measured values in `config/calibration.yaml`, removed rows in
  `reports/calibration_log.csv`.

### Permission to scrape (read on 28 Dec 2026)
| Store | robots.txt | Terms or policies page |
|---|---|---|
| Techarc | Allows everything we use | `/terms-and-conditions/`: nothing about automated access |
| TechMatched | Blocks only cart, search and admin addresses | `/terms-and-condition/`: nothing about it |
| JunaidTech | Blocks only cart, account and wishlist | `/policies`: nothing about it |

### Measured on 28 Dec 2026
- Products: Techarc 995, TechMatched 263, JunaidTech 100 (its page limit). All have a price.
- Models: 834 in total, 122 of them in at least 2 stores and 37 in all 3 (gate: 25).
- In at least 2 stores by category: mice 28, keyboards 24, headsets 15, RAM 14, controllers 12,
  fans 11, USB drives 11, mouse pads 7.
- Computing order lines: 15,902 used, 31 removed for having no price.

### Hand check of 20 matches
- 18 confirmed, 2 wrong. The 16 picked at random were all right; both wrong ones were among the 4
  picked for the largest price gaps.
- Wrong: HyperX Pulsefire Haste 2 Wired (1.62 times) and SteelSeries QcK Medium (1.49 times). Each is
  now two models with one store. Answers are read from `data/clean/match_check.csv`, so they also
  hold for later snapshots. Keep a copy of that file: it is not in git.

### Rules for dropping products
Raw files are never changed. `reports/dropped_products.csv` lists each drop with prices and reason.
- **Price gap:** a model is dropped if its highest store price is over 1.7 times the lowest
  (`max_price_ratio`). Dropped 1: Razer Viper V2 Pro HyperSpeed, Rs. 57,000 and Rs. 18,000. The hand
  check confirmed it is the same product, so one store's price is probably a mistake.
- **Not new:** used, open box or refurbished in the title, category or store badge. Skipped 17
  listings: 7 open-box headsets, 9 used motherboards and 1 used RAM stick. The matcher already left
  these out; now they are logged too.
- The shop's 60 products must be chosen from `data/clean/competitor_matches.csv`, which no longer
  holds any of these.

### Known limits
- Every listing seen was in stock. The stores seem to hide sold-out products, so a product that
  disappears may be out of stock or discontinued.
- Techarc's server timed out twice today. Timeouts are retried after 30, 60 and 120 seconds.
- Matching prefers missing a match to making a wrong one. Vague names stay unmatched.
- Mouse pads have only 7 matched models for 10 planned SKUs, so at least 3 pads will have one
  competitor price. One competitor price is accepted for a SKU.
- Month factors depend on how sale days are defined: November is 1.11 with a 29-day window and 0.97
  with the 91-day window we use. Two years are too few to be sure of any month.
- Only 20 real SKUs sell 0.2 units a day or more, split over two bands of 15 and 5. Both are below
  the 20-SKU minimum, so those bands cannot be used in the realism test.

### Notes for Phase 1B
- Our online channel is cash on delivery, so use `cancelled_rate_cod` and
  `refunded_or_returned_rate_cod`. Over all payment types the cancelled rate is about three times
  higher. They apply to online orders only (`order_outcome_rates` in `config/simulator.yaml`).
- Use only entries with `group: fitted` to set parameters.
- `payment_mix` was measured as 66% prepaid and 34% COD, but our online shop is COD only. Decided in 1B:
  left out of the realism comparison.

## Phase 1B: Simulated dataset (28 Dec 2026)

### Decisions by the owner
- The shopkeeper interview overrides Kaggle. The values, and Kaggle's, are in section 0 of
  `DATA_SPEC.md`. The interview notes themselves are not in this repo.
- 18 items a day are completed sales. Online: 12% cancelled (measured) and 5% refused or returned
  (assumed). Counter returns are 1%, not the 2% first written in the spec.
- August and September are 1.5 times a normal month in both channels.
- 12 online sale days a year at 3 times normal, listed in `config/calendar.yaml` for the models.
- The 60 products are fixed in `config/shop_products.csv`, in git. The GitHub repo was checked on
  28 Dec 2026: it exists with our login and is invisible without it, so it is private.

### Decisions by Claude, to be able to defend
- Kaggle months are used online at **half strength** outside Aug-Sep. At full strength June (1.37)
  would come close to the interview's peak of 1.5. The counter is flat outside the peak.
- Closed on 3 days at each Eid, both channels.
- Rare errors are injected as exact counts, and a line gets at most one error that destroys
  information (`config/mess.yaml`).

### Built
- `simulate`: products, world, shop, export, corrupt, report. `evaluate/realism.py`.
- `uv run python -m pricing.cli generate` writes 52 files to `data/raw/`, the answer key to
  `data/truth/`, and `data_card.md`, `realism.csv`, `raw_patterns.png` and `data_manifest.csv` (file
  fingerprints) to `reports/`. It never touches `competitors/live/`.
- `frozen: true` is set in `config/simulator.yaml`, so `generate` refuses to replace existing files.
  On a computer without them it rebuilds them and compares the fingerprints.

### Measured
- Completed sales 13,271 units (18.2 a day, 60% counter); ordered 14,434 (19.8 a day). About 4.8% of
  demand is lost to stock-outs. Every product has 3 to 6 stock-outs.
- 7,801 genuine counter lines in 24 POS files, 6,262 online lines, 43,080 stock rows, 767 purchases
  and 86,724 competitor rows. All mess rates are in `reports/data_card.md`.
- Before corruption, bills and orders add up exactly to the ledger. The same seed gives the same files.
- Realism, held-out group: 3 of 9 compared statistics are close and 6 are mismatches.

### Gate (29 Dec 2026)
- Lint and all 181 tests pass. The owner opened the POS files in Excel and closed the gate.
- After that, all 52 raw files still matched `reports/data_manifest.csv`, so nothing was regenerated.
  A separate rebuild with seed 42 gave the same raw files and the same answer key.
- To check the raw files, use `fingerprints` in `simulate/report.py`, not a plain file hash: XLSX files
  store their creation time, so only their cell values are compared.

### Known limits
- **Our sales are easier to forecast than real ones.** At the same sales level, day-to-day variability
  is 20% to 29% lower than for real products, and sales fall on 28% to 86% more days. Real products
  sell in bursts. Not tuned away, because these statistics are held out.
- The top 20% of products sell 49% of online units, against 78% in the real data: 60 chosen products
  have no long tail of slow sellers.
- Units per order match the real data, but this is weak evidence: the real value had been seen before
  the simulator's setting was chosen.
- Identical files were checked on this Windows laptop only, not yet on macOS or Linux.
- Simulated discounts on online sale days (22% on most lines) nearly remove the margin of
  controllers and RAM on those days.

### Notes for later phases
- 2: `data/truth/daily.parquet` has the true status of each SKU-day and `pos_export_missing`.
  `error_log.csv` uses the ledger's `line_id`; ids starting with `V-`, `B-` and `T-` are lines that
  exist only in the raw files (void copy, bill discount, test bill). `pos_lines.parquet` says which true
  line and product is behind each line of each POS file, for scoring item matching and deletions.
- 2: cleaning may not read `config/shop_products.csv` or `config/mess.yaml`; the rule 1 test blocks it.
  Use `catalog/item_list.csv`. Cleaning uses the stock register only to find stock-outs.
- 2: **to decide before cleaning:** lines that cannot be recovered hold 1.2% of all units (4 missing
  days 51 units, `MISC ITEM` 120 units). Suggested: leave both out of "total units within 1%" and report
  them separately.
- 2: on 246 SKU-days stock ended at zero but nobody was turned away. The shop cannot tell these from
  stock-outs, so even perfect records give a precision of about 0.88.
- 2: `DiscPct` has two decimals, so a correct NetTotal can differ by up to about Rs. 6.
- 2: codes in scientific notation cannot be recovered, so those two files need name matching.
- 5: other seeds: call `pricing.simulate.run.generate(seed, raw_dir, truth_dir)` with other folders.

## Phase 2: Cleaning (29 Dec 2026)

### Decisions by the owner
- "Total units within 1%" leaves out only the `MISC ITEM` units. Units of the four missing export
  days count as our error.
- A day that ends with zero stock is a stock-out. Two separate flags, `ran_out_during_day` and
  `no_stock_all_day`, let Phase 3 treat them differently.
- Duplicates are compared by count per file, rates with nearby dates of the same product, and
  power-cut bills move to the previous **open** day.

### Built
- `clean`: readers, logged steps, item matching and the SKU-day table. All limits are in
  `config/clean.yaml`. Run `uv run python -m pricing.cli clean` (about 10 seconds).
- `evaluate/cleaning.py`: `uv run python -m pricing.cli evaluate` scores the result against the answer
  key and writes `reports/cleaning_score.csv`. It returns an error code if a gate fails.
- Seven tables in `data/clean/`. The main one is `sku_day.parquet`: 60 products x 730 days.
- Reports: `cleaning_log.csv` (rows per step), `cleaning_corrections.csv` (old and new value of every
  corrected date, amount, rate and quantity) and `unmatched_items.csv`.

### Measured (`reports/cleaning_score.csv`)
| Score | Result | Gate |
|---|---|---|
| Total units, without `MISC ITEM` | -0.36% (14,262 of 14,314) | within 1%: passed |
| Total units, everything included | -1.19% (14,262 of 14,434) | |
| Lines with the correct product | 100% (13,946) | at least 97%: passed |
| of these, till lines matched by name | 100% (812) | |
| Exact duplicates left | 0 of 104 | 0: passed |
| Genuine rows wrongly deleted | 0 of 7,801 | below 0.5%: passed |
| Quantity and rate typos repaired | 28 of 28, no correct value changed | |
| Any stock-out: precision, recall | 83.2%, 95.5% | reported |
| No stock all day: precision, recall | 95.8%, 95.0% | reported |
| Ran out during the day: precision, recall | 14.5%, 98.0% | reported |
| Till revenue, everything included | -0.66% | |
| Listed price correct on days with a sale | 100% | |
| Listed price correct when carried forward | 67.7%, mean error 2.1% | |

Unrecoverable: 120 `MISC ITEM` units and 52 units on the missing export days.

### How the limits were chosen
- No cleaning rule or limit was changed after the first scoring run. An independent review led to fixes in
  reporting only: empty revenue on missing days, logged `MISC ITEM` money and uncertain titles, a check
  of purchases and stricter scoring. No gate score moved.
- Name matching was set on 400 different typed names whose item code was still readable, so the right
  answer was known from the raw files: 98.8% accepted, none wrong.
- **Say this in the viva:** the same developer (with Claude) wrote the mess and read that code before
  writing the cleaning. The misspelling list and error settings are not used, but the rules look for
  the kinds of error we knew existed. The 100% scores are therefore the best case; a real shop
  would have errors nobody expected.

### Known limits
- The shop knows a price only when something sells. On days without a sale the price is carried
  forward, and on 32% of those days the real price had already changed.
- Perfect stock counts would still give a precision of only 88%, because on 246 SKU-days stock ended
  at zero and nobody was turned away.
- 962 stock counts between a negative count and the next stock-take are not trusted
  (`stock_count_ok`). Those days keep the status `open`, although some were stock-outs.
- **Known and not fixed:** the register is sometimes already too low before it turns negative, so 129 of
  the 2,156 stock-out days really had stock. A rule for this was proposed, but its benefit was measured
  with the answer key, so it was not adopted.
- `sku_day` leaves out `MISC ITEM` lines: 120 units, Rs. 1,212,586.
- 17 rates had too few nearby sales to be checked, and nothing can be checked on `MISC ITEM` lines.
- Shared bill discounts give the right bill total, but 2.2% of line amounts are off by more than Rs. 1.
- 2,190 competitor rows were removed: 2,003 for another pack size and 187 with an uncertain title.

### Notes for later phases
- 3: `units` is empty on closed and missing-export days, never zero. `units_online` is still known on
  missing-export days.
- 3: prices are wrong more often on days without sales (see above). **`price_seen` and
  `days_since_price_seen` must never be features**: they show whether something sold that day.
- 3: `ran_out_during_day` is mostly days when stock hit zero exactly, so removing them all loses
  selling days and pulls average demand down slightly.
- 3: `price` and `unit_cost` are empty before the first sale or delivery. The cost and price in
  `item_list.csv` are those of the last day and must not be used for the past.
- 3: use `stock_count_ok` as well as `status`: 85 real stock-outs are hidden behind untrusted counts.
- 3: `closing_stock` and `delivered_units` must not become sales features. Sales could be worked out from
  them.
- 3: `revenue` and `revenue_counter` are also empty on missing-export days; `revenue_online` is known.
- 5: `outcome` in `online_lines.parquet` and returns in `pos_lines.parquet` give the delivered share.

## Phase 3: Exploration and features (29 Dec 2026)

### Decisions by the owner
Written in `PLAN.md` and committed (`99671a4`) before any model was run:
- One row per SKU and week, forecast for next week, from full past weeks only.
- The forecast price is the last price known on the day before the week.
- `price_elasticity` is a separate column: the listed price, or the midpoint of the last and next seen
  log price in weeks without a sale. Phase 4 also reports `price_carry_forward`.
- Days when stock ran out during the day are kept. Days with no stock all day or an untrusted stock count
  are left out, whatever they sold.

### Built
- `features/features.py` and `config/features.yaml`. `uv run python -m pricing.cli features` writes
  `data/clean/features.parquet` and `reports/features_log.csv`. The lists `FEATURES` and `OUTCOMES` in the
  code say which columns a forecast may use.
- `tests/test_features.py` and `notebooks/exploration.ipynb` with 6 charts (`reports/figures/`). The
  charts leave out the test period.

### Measured (`reports/features_log.csv`)
- 6,240 SKU-weeks. **379 (6.1%) are left out** for having fewer than 4 available days, 28 of them in the
  test period. Their available days held 274 units.
- 5,349 SKU-weeks for training and 512 for the final test (from 29 Sep 2026).
- 1,354 training weeks (25%) had no sale, so their elasticity price is not observed. 14 have none
  at all, because nothing had sold yet.

### Gate
Sales, prices, stock, costs and competitor prices after day T are changed and the tables are rebuilt.
All features of weeks up to T+7 stay identical, for three values of T, on a small made-up shop and on
the cleaned data. The same test shows that the elasticity prices do change, so it would catch a price from
inside the week.

An independent review recomputed 16 columns for 12 products and found no difference. Six errors planted
in scratch copies of the code (wrong lag, wrong average and similar) are all caught by the tests.

### Known limits
- Weeks run Tuesday to Monday, and the first 2 days of the data are not used.
- The gate starts from cleaned lines. Phase 2 checks a rate against nearby sales, later ones too, so 16
  corrected typos may have used later sales.
- `available_days` is only known after the week. Models may adjust the target for it but may not use it
  to forecast.

### Notes for Phase 4
- Early weeks have empty lags, and `unit_cost` is empty before the first delivery.
- For each validation fold, call `elasticity_prices` again with the first day of that fold.
- Rule 5 in `CLAUDE.md` was updated in Phase 4 to match the weekly design.

## Phase 4: Forecast and elasticity (29 Dec 2026)

### Decisions by the owner
- The main elasticity version is `controlled_midpoint`. It was fixed and committed (`31a70c4`) before any
  estimate was compared with the answer key, and it does not change.
- The truth for a category is the plain average of its products' true elasticities.
- Saved models are trained on the weeks before 29 Sep 2026 only, so Phase 5 can test on unseen weeks.
- **The elasticity gate failed and is recorded as failed.** The limit stays 0.5. Nothing was repaired,
  because any repair would be chosen after seeing the answers.
- The choices for the optimiser are written in `PLAN.md`, Phase 5.

### Built
- `models`: metrics, forecast, elasticity and `run.py`. `uv run python -m pricing.cli train` (about 80
  seconds) saves models, metadata and metrics in `models/`, which is not in git.
- `evaluate/models.py`: noise limit, elasticity errors and the gate. `pricing.cli evaluate` writes
  `forecast_scores.csv`, `elasticity_scores.csv`, `elasticity_summary.csv`, `elasticity_sku_scores.csv` and
  `phase4_gate.csv` to `reports/`.
- Settings are in `config/models.yaml`: 3 tried for the forest and 4 for boosting, chosen on the folds.
- New libraries: `scikit-learn` and `statsmodels`.

### Measured: weekly WAPE (`reports/forecast_scores.csv`)
| Period | Last week | 4-week average | Forest | Boosting | Noise limit |
|---|---|---|---|---|---|
| Fold 1 | 0.768 | 0.653 | 0.640 | 0.646 | 0.569 |
| Fold 2 | 0.843 | 0.697 | 0.636 | 0.636 | 0.567 |
| Fold 3 | 0.794 | 0.682 | 0.634 | 0.632 | 0.598 |
| Fold 4 | 0.639 | 0.532 | 0.503 | 0.486 | 0.438 |
| All folds | 0.744 | 0.627 | 0.590 | 0.585 | 0.530 |
| **Final 9 weeks** | 0.733 | 0.625 | 0.592 | **0.553** | 0.475 |

- The final weeks were opened once, after commit `3951e40`. Nothing was changed afterwards.
- In the final weeks both models forecast too much: boosting 9%, forest 13%, 4-week average 4%.
- For products under 1 unit a week, no model beats the 4-week average in the final weeks (boosting 1.268,
  average 1.239, limit 1.117). RAM: boosting 0.659, average 0.710, limit 0.523, and 39% too high.

### Measured: elasticity (`reports/elasticity_scores.csv`)
| Category | Truth | Naive | Controlled, carry-forward | Controlled, midpoint (main) | Forest |
|---|---|---|---|---|---|
| Controllers | -3.93 | -2.11 | -3.12 | -3.38 | -1.28 |
| Fans | -2.66 | -1.34 | -3.15 | -3.35 | -1.31 |
| Headsets | -3.26 | -2.28 | -3.34 | -3.58 | -1.29 |
| Keyboards | -3.67 | -3.76 | -3.74 | -4.08 | -1.09 |
| Mice | -3.41 | -3.59 | -3.84 | -4.07 | -1.01 |
| Mouse pads | -2.22 | -2.30 | -2.81 | -2.95 | -0.87 |
| USB drives | -3.08 | -0.54 | -3.32 | -3.55 | -1.16 |
| **Average error** | | 1.001 | 0.386 | **0.547** | 2.033 |
| 95% intervals that hold the truth | | 5 of 7 | 7 of 7 | 7 of 7 | 0 of 7 |

Per product, main version: average error 0.62, and 53 of 55 intervals hold the truth.

### Gate
| Check | Result |
|---|---|
| A model beats the 4-week average in all 4 folds | Passed, both models |
| Noise limit beside every score | Passed |
| Average elasticity error at most 0.5 | **Failed: 0.547** |
| Every estimate has a 95% interval | Passed |

Why it failed:
- Too little data: before pulling, the standard error of a category is about 0.64 on average, larger than
  the limit itself.
- The estimates are too steep by 0.39 on average.
- **Calculated after the result, explanation only:** demand also falls faster when we are over 10% dearer
  than the cheapest competitor. Counting that drop in the truth, the error is 0.365. This does not replace
  the gate's number.

The gate test is a strict known failure: it is reported if the check ever starts to pass. `evaluate`
accepts only this failure, and only at 0.547.

### Independent review
No leak or formula error was found. Fixed before the final weeks were opened: price changes were counted
twice when a price changed inside a week, an empty forecast was skipped silently, and the noise limit was
called a strict minimum. The rule 1 test now also blocks the reports that hold true elasticities.

### Known limits
- The settings were chosen on the same folds that are scored, so fold scores are slightly flattering.
- The noise limit knows the true **mean** demand. Absolute error is lowest at the median, so the limit is a
  yardstick, not a strict minimum.
- Eid shares count calendar days, not available days. This moves the main estimates by at most 0.03.
- The simulator's settings had been read before the models were designed. The design follows `PLAN.md`, and
  the rule about being 10% dearer was not used.

### Notes for Phase 5
- **To decide before the first run:** use one elasticity per category, or one per product
  (`elasticity_sku.parquet`)? The HOLD rule uses the category interval. No category reaches above -1
  (highest -1.73), but 9 of 55 product intervals do. Per-product values exist for the midpoint version only.
- Products have 13 to 37 seen price changes in the training weeks (`price_changes`).
- The forecast is units per 7 available days. Multiply by `planned_open_days` / 7 for the coming week.
- `models/` may be read by the optimiser. `reports/elasticity_*` may not: they hold the truth.

## Phase 5: Price optimiser (29 Dec 2026)

### Decisions by the owner
Written in `PLAN.md` and `config/optimize.yaml` and committed (`eda6bbf`) before any price was scored:
- One midpoint elasticity per category. Carry-forward is a sensitivity check only.
- HOLD below 10 seen price changes, besides the rules already in the plan.
- Each product in each of the final 9 weeks is a separate decision. 10 other seeds instead of 5.
- The gate needs more profit than keeping prices on the frozen dataset **and** on average over the seeds.
- The forecast bias of the final weeks is not corrected.

### Built
- `optimize`: limits, engine, inputs and `run.py`. `uv run python -m pricing.cli optimize` writes
  `reports/recommendations.csv` for the week from 1 Dec 2026.
- `evaluate/pricing.py`: true profit from the simulator's own formula, with the competitor-price drop,
  bargaining, online discounts, cancelled, refused and returned orders. Stock-outs are ignored for all.
- `evaluate/seeds.py`: whole pipeline on 10 other shops, about 100 seconds, in `data/truth/seeds/`.
  `evaluate` reruns seeds made with older rules. Model settings come from the frozen dataset.

### Measured: true profit against keeping current prices
Whole shop, RAM included at its current price. Sources: `pricing_comparison.csv` and `pricing_seeds.csv`.

| Method | Frozen | Share of possible gain | Seeds: average | Worst | Best | Seeds with a loss |
|---|---|---|---|---|---|---|
| Keep current price | 0% | 0% | 0% | 0% | 0% | 0 |
| Cost plus fixed markup | +4.56% | 84% | +3.42% | +1.90% | +4.92% | 0 of 10 |
| Random Forest sweep | +2.95% | 54% | +0.57% | -0.43% | +1.51% | 3 of 10 |
| **Our engine** | **+2.19%** | 40% | **+2.01%** | -0.26% | +4.20% | 1 of 10 |
| Our engine, carry-forward (sensitivity only) | +3.26% | 60% | +1.67% | -0.43% | +3.18% | 2 of 10 |
| Perfect knowledge | +5.44% | 100% | +4.42% | +2.96% | +5.42% | 0 of 10 |

- In rupees, on the frozen dataset over 9 weeks: Rs. 2,700,078 kept, Rs. 2,759,164 with our engine.
- Changed prices that lowered true profit: engine 41%, forest 30%, cost plus 20% (frozen); engine 33%,
  forest 43%, cost plus 26% (seeds).
- Our engine beats the forest sweep in 9 of 10 seeds, but not on the frozen dataset.

### Cost plus fixed markup beats our engine, in all 10 seeds and on the frozen dataset
This must be said openly in the report. Explanation, **found after the result**:
- The simulator sets every cost so that the best margin is 1 / |elasticity|, and prices vary around that
  point at random. So the shop's usual markup is already almost the best one: 1.83 against a true best of
  1.82 for mouse pads, 1.40 against 1.42 for mice. A real shop has no such guarantee.
- Our elasticities are too steep (Phase 4), so the engine asks for too small a markup: 1.51 for mouse pads
  and 1.33 for mice. Of its 248 price cuts 59% lowered
  true profit, against 0% of its 111 rises.
- Nothing was changed after seeing this.

### HOLD and limits (`pricing_holds.csv`, `pricing_limits.csv`)
| Outcome of our engine | Frozen (540 decisions) | 10 seeds (5,400) |
|---|---|---|
| Price changed | 359 | 3,165 |
| HOLD: gain under 0.5% | 131 | 1,388 |
| HOLD: RAM | 45 | 450 |
| HOLD: interval reaches above -1 | 0 | 342 |
| HOLD: no price satisfies all limits | 5 | 46 |
| HOLD: fewer than 10 price changes | 0 | 9 |

- On the frozen dataset, 58% of the engine's changed prices sit at a limit: 48% at the 10% maximum change,
  8% at the price history and 6% at the competitor gap. Over the seeds it is 72%.
- 51 more frozen decisions are HOLD although a better price was blocked, 32 of them by the low-stock rule.
- Next week (from 1 Dec 2026): 41 products change, 19 HOLD (13 small gain, 5 RAM, 1 no allowed price).

### Gate
| Check | Result |
|---|---|
| No limit is ever broken: 10,000 random products for the engine, 3,000 for the other methods, all real decisions | Passed, 0 broken |
| Engine above "keep" on the frozen dataset | Passed, +2.19% |
| Engine above "keep" on average over 10 seeds | Passed, +2.01% |

### Independent review
Done before any true profit was seen. It found no error in prices or profit; a separate calculation of true
profit agreed in 180 of 180 cases. Fixed: prices blocked by two limits together were not counted as at a
limit, some HOLD reasons claimed a better price that did not exist, and products were counted wrongly
across seeds.

### Known limits
- **Forecast bias:** boosting forecast 9% too much in the final weeks. It is not corrected, so rupee amounts
  are too high. The chosen price and the percentage gain do not depend on the forecast level.
- Expected rupees use the listed price, without bargaining and online discounts. True profit has both.
- Expected gains rest on elasticities that are too steep on average, so gains from cuts can be too hopeful.
- Each week is a separate decision. The gain of following the engine for months was not measured.
- A price outside a limit stays there when moving it back is not expected to gain 0.5%. The reason says so.

### Notes for later phases
- 6 and 7: call `recommend(item, rules)` for one product; `rules` may carry the user's own limits.
- 7: show percentages first and rupees second.
- 8: tell the cost plus result, its explanation and the wrong-assumption check below.

## Wrong-assumption check (29 Dec 2026, part of Phase 8)
**B and C were designed after seeing the Phase 5 result.** The design was committed before any code (`d7cf25a`),
each scenario was run once, and nothing was tuned afterwards. The frozen data and the engine did not change.
Command: `uv run python -m pricing.evaluate.scenarios`. Sources: `reports/wrong_assumptions.csv` and
`wrong_assumptions_by_seed.csv`.

- **A:** current simulator, the Phase 5 result.
- **B:** each category's usual markup is off by a random share (sd 15%, limit 30%). Costs move, prices do not.
- **C:** straight-line demand instead of constant elasticity, with the original markups.

True profit against keeping current prices, 10 seeds each: average (worst to best), seeds with a loss.

| Method | A. Current | B. Wrong markups | C. Straight-line demand |
|---|---|---|---|
| Cost plus fixed markup | +3.42% (+1.90 to +4.92), 0 | +3.45% (+1.61 to +6.15), 0 | +6.68% (+3.58 to +9.83), 0 |
| Random Forest sweep | +0.57% (-0.43 to +1.51), 3 | +1.23% (-1.04 to +5.00), 5 | +0.38% (-1.34 to +1.64), 3 |
| **Our engine** | +2.01% (-0.26 to +4.20), 1 | **+4.49%** (+2.40 to +6.23), 0 | +3.17% (-2.15 to +8.90), 2 |
| Our engine, carry-forward (sensitivity) | +1.67% (-0.43 to +3.18), 2 | +3.51% (+1.30 to +5.44), 0 | +2.30% (-2.81 to +7.37), 2 |
| Perfect knowledge | +4.42% (+2.96 to +5.42), 0 | +6.36% (+4.71 to +10.72), 0 | +8.06% (+5.01 to +11.26), 0 |
| **Our engine beats cost plus in** | 0 of 10 | 7 of 10 | 0 of 10 |
| **Our engine beats the forest in** | 9 of 10 | 9 of 10 | 9 of 10 |

What it means:
- Cost plus wins when the shop's usual markup is already right (A and C). When it is not (B), our engine is
  better on average and in 7 of 10 seeds. Seven of ten alone is not strong evidence.
- In C the engine uses the wrong demand curve. It still gains on average, but it is less safe: 2 seeds lose, and
  it gets 38% of the possible gain, against 45% in A and 72% in B.
- Separate elasticity beats the forest sweep in 9 of 10 seeds in all three scenarios.
- B was built to remove the advantage of cost plus, so it shows *when* our engine helps, not that it is
  better in general. How far real markups are from the best ones is not known.

Change during the run, before any result was seen: in C, seed 6 had one product (02630) with too little demand
for 3 to 6 stock-outs, and the simulator stopped. That product now keeps the closest attempt, 1 away from
the target. The normal simulator still stops with an error, and seed 42 still rebuilds the frozen files.

## Real-data check (29 Dec 2026, part of Phase 8)
Our own feature, forecast and elasticity code on the Kaggle orders. The rules were committed before any model was
run on them (`dcd2329`) and nothing was tuned afterwards. A second run, only to write undefined scores as blank,
gave identical numbers. Command: `uv run python -m pricing.evaluate.real_data` (about 80 seconds). Settings:
`config/real_data.yaml`. Sources: `reports/real_data_log.csv`, `real_data_size.csv`, `real_data_forecast.csv` and
`real_data_elasticity.csv`.

**Data:** 544,843 order lines of all categories. 725 products qualify at some time (30 order lines, 3 prices, 8 weeks
with orders). The final 9 weeks hold 233 products and 2,515 units.

### Forecast: weak
Weekly WAPE:
| Period | Last week | 4-week average | Forest | Boosting |
|---|---|---|---|---|
| Fold 1 (Black Friday 2017) | 2.207 | 2.696 | 2.560 | 1.717 |
| Fold 2 | 1.357 | 2.873 | 1.895 | 1.390 |
| Fold 3 | 1.325 | 1.309 | 1.002 | 0.994 |
| Fold 4 | 1.285 | 1.639 | 1.139 | 1.001 |
| All folds | 1.432 | 1.817 | 1.375 | 1.141 |
| **Final 9 weeks** | 1.333 | 1.386 | 1.341 | **1.232** |

- Boosting beats the 4-week average in all 4 folds and in the final weeks, as on the simulated shop. It loses to
  "last week" in fold 2.
- **Every error in the final weeks is above 1. Forecasting zero for everything would score exactly 1**, so these
  forecasts are not usable for ordering stock.
- Boosting forecasts 18% too little in the final weeks, the 4-week average 20% too much.
- Likely reasons, not tested: demand comes in short sales, products come and go, and the orders hold no stock, no
  competitor prices and no list of planned sale days. There is no noise limit here, because nobody knows the true
  demand.

### Elasticity: believable, not proven
| Version | Average of 11 categories | Lowest to highest | Interval below 0 | Our engine would HOLD |
|---|---|---|---|---|
| Naive | -3.67 | -4.94 to -2.01 | 11 of 11 | 1 |
| Controlled, carry-forward | -3.00 | -3.93 to -2.12 | 11 of 11 | 1 |
| **Controlled, midpoint (main)** | **-3.28** | -4.29 to -1.85 | 11 of 11 | 1 (Home & Living) |

- Demand falls when the price rises in every category. Computing, the nearest to our shop: -3.53 (-5.44 to -1.62).
- **These numbers are probably too steep.** A price cut there usually comes with advertising, and the regression
  gives the price all the credit. Controlling for sale days and Eid moves the average from -3.67 to -3.28, but adverts
  for a single product are not in the data.
- The price is only seen when something is ordered, and 47% of the weeks had no order.
- The results do not show that our simulated elasticities are right, and they were not used to change anything.

### What to say in the viva
The code runs on real orders and finds a sensible price effect, but on a marketplace with promotions and without
stock data it cannot forecast single products well. A real shop would have to record stock, planned promotions and
competitor prices.

## Phase 6: API (29 Dec 2026)

### Built
- `src/pricing/service.py`: loads the saved outputs once and re-runs the optimiser with the user's limits.
  **The dashboard must use it too**, so the two can never give different answers.
- `src/pricing/api.py`: the six planned endpoints and nothing else. It only checks input and calls `service`.
  Start it with `uv run uvicorn pricing.api:app` and open `/docs`; every endpoint has an example.
- `optimize` now also saves `models/decision_inputs.parquet`, what the engine knows about each product. The
  recommendations did not change.
- `config/service.yaml`: the lowest and highest value a user may give each limit.
- `config/product_links.csv`: 132 store links for the 60 products, without prices. It is a copy of the links in
  `shop_products.csv`, which stays sealed because it holds the simulator's prices. A test compares the two.

### Behaviour
| Input | Answer |
|---|---|
| Unknown product | 404, says how a SKU looks and where the list is |
| Limit out of range, misspelled or not a number | 422, names the field |
| RAM in `/optimize` | 200, HOLD, "supply price shock", whatever the limits |
| RAM in `/elasticity` | 200, no estimate, same reason. RAM is still forecast |
| Saved outputs missing | The API does not start and says which command to run |

- Scraped prices carry their own date (29 Dec 2026) beside the simulated price of 30 Nov 2026. They are not used
  in the recommendation.

### Gate
| Check | Result |
|---|---|
| API tests, with bad input | Passed |
| Scraper tests on saved pages, with a missing price and an out-of-stock product | Passed. All 1,358 real listings of 29 Dec are in stock with a price, so those two cases use small invented pages |
| All 60 products give the same action, price and reason as `recommendations.csv` | Passed |

### Independent review
Fixed: NaN or Infinity in a request crashed with a 500, and the first test for it passed for the wrong reason;
with the revenue objective the reason did not say that profit can fall; limits were named differently in the
answer and in the request; the simulated competitor price behind the competitor limit was not shown.

The optimiser's code changed (reason text for revenue, saving its inputs), so the 30 shops of the seed runs were
run again with the same settings. All prices and decisions are identical, true profit agrees to 13 digits, and no
report changed.

### Known limits
- Expected units and profit are demand. They ignore stock, also for a product that is out of stock.
- One weekly error (55%) is shown for every product. Slow products are much worse, fast ones better.
- The price history limit and the HOLD rules cannot be changed by the user, on purpose.
- After running the pipeline again, restart the API: outputs are read once.
- No login, as stated in the plan.

### Notes for Phase 7
- Call `service.optimize(sku, limits, objective)`; it raises `InvalidLimit` and `UnknownProduct`.
  `service.LIMIT_RANGES` gives the ends of the sliders.
- The design brief came later: `docs/DESIGN.md`.

## Phase 7: Dashboard (29 Dec 2026)

### Built
- `dashboard/app.py` with four pages in `dashboard/views/`: This week's prices, Product, Does it work?, How it works.
  Start it with `uv run streamlit run dashboard/app.py`. It works without internet; the font is stored locally.
- `docs/DESIGN.md` decides pages, look and words. `PLAN.md` was changed to match it. The owner approved the style
  after the Product page, and asked for seven changes, listed at the end of `DESIGN.md`.
- `service.py` gained `recommendations`, `curve`, `history` and `till_sample`. The curve uses the engine's own formula
  and limit checks, so there are no pricing rules in the dashboard.
- Streamlit needs `pyarrow` below 27, so 26.0.1 is used now. All earlier tests pass unchanged with it, except that the
  invented metrics in `test_api.py` gained a forecast bias, which the service now reads.

### Behaviour
| Case | What the page shows |
|---|---|
| Demo product 04760, aim for profit | Raise to Rs. 11,300, +3.0% expected profit |
| The same, aim for revenue | "Not recommended: profit falls 24%", and a button back to profit |
| RAM | Hold, the supply price shock in plain words, the price history instead of a curve |
| No price meets every limit (03330) | Hold, the curve without a band of allowed prices |
| Filters without a match | A message and a "Clear filters" button |
| Saved outputs missing | A message with the command to run |

- Home: 41 prices to change, 19 to hold, +3.5% expected profit for the whole shop. This is the engine's own forecast. The
  gain measured against the truth in Phase 5 was +2.19%. The page says that it is a forecast.

### Rule 1
`dashboard/views/evidence.py` may read `reports/elasticity_scores.csv`, which holds true elasticities, to show the
estimates beside them. The owner agreed. The test allows this one file and this one report only, and a new test checks it.

### Gate
| Check | Result |
|---|---|
| Every page opens without errors | Passed, also for all 60 products and both aims |
| Changing a limit updates the recommendation | Passed, every slider at both ends |

### Independent review
No wrong price, gain or chart position in 7,800 combinations of product, aim and limits. Fixed, all in the words:
- "Measured" listed sale spikes, payment types and all months, which the interview or our own choice decided. The page
  now separates real, measured, told by the shopkeeper and assumed.
- 14,434 units were called "sold"; they were ordered.
- The competitor column on the home page did not say that it is simulated.

### Known limits
- After running the pipeline again, restart the dashboard: outputs are read once.
- A click on a product in the home page's table opens it as a new visit, so filters are not kept.
- Moving to another page resets the sliders to the shop's usual limits.

## Open issues
- Closed: one letter in `data/raw/pos/SalesReport_Oct-2026.csv` was changed by accident on 29 Dec. The file
  was restored from a rebuild that matches the manifest. No result had used the changed file.
- With about 13,000 units, forecasts and elasticities will be noisier than in the first plan,
  most of all for fans and controllers.
- Work started on 28 Dec, about one day behind the schedule in `PLAN.md`.
- Instructor approval for simulated data: not confirmed yet.
- Docker was not found on the development laptop. It is optional now: only if everything else is done.
- Run the scraper on 29 and 30 Dec as well. Missed days cannot be collected later.
- Git: use a **private** GitHub repo. The Kaggle file, scraped files and saved pages must never be
  pushed. `reports/dropped_products.csv` holds 18 real store prices, so remove it, from the history
  too, if the repo is ever made public.
- Files not in git that need a backup copy: `data/clean/match_check.csv`,
  `data/reference/junaidtech_links.json` and `data/raw/competitors/live/`.
- **The GitHub repo is public**, seen without a login on 29 Dec 2026, after the first deployment. Its history
  holds `reports/dropped_products.csv`. Make it private again, or remove that file from the history.
- `reports/store_prices.csv` holds the latest real price of our 60 products (132 store links) and is in git, so
  that the API and dashboard show the same prices everywhere. `scrape` updates it. It must be committed and pushed
  after each scrape to reach the deployed app. The scraped files themselves stay out of git.
- The other saved outputs the apps read are in git too: four files in `models/`, three in `data/clean/` and
  `data/raw/pos/SalesReport_Oct-2026.csv`. After running the pipeline again, commit them together.

## Later
Ideas that are out of scope for now.
