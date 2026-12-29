# Progress

| Phase | Status | Gate |
|---|---|---|
| 0 Setup | Done, 28 Dec 2026 | Passed |
| 1A Real prices and calibration | Done, 28 Dec 2026 | Passed |
| 1B Simulated dataset | Done, 29 Dec 2026 | Passed; dataset frozen, tag `data-frozen` |
| 2 Cleaning | Done, 29 Dec 2026 | Passed |
| 3 Exploration and features | Done, 29 Dec 2026 | Passed |
| 4 Forecast and elasticity | | |
| 5 Price optimiser | | |
| 6 API | | |
| 7 Dashboard | | |
| 8 Packaging and report | | |
| 9 Viva and submission | | |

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
- Rule 5 in `CLAUDE.md` still says that sales features are at least 7 days old. The weekly design
  replaces it: full past weeks, up to the day before the target week.

## Open issues
- With about 13,000 units, forecasts and elasticities will be noisier than in the first plan,
  most of all for fans and controllers.
- Work started on 28 Dec, about one day behind the schedule in `PLAN.md`.
- Instructor approval for simulated data: not confirmed yet.
- Docker was not found on the development laptop. It is needed for Phase 8.
- Run the scraper on 29 and 30 Dec as well. Missed days cannot be collected later.
- Git: use a **private** GitHub repo. The Kaggle file, scraped files and saved pages must never be
  pushed. `reports/dropped_products.csv` holds 18 real store prices, so remove it, from the history
  too, if the repo is ever made public.
- Files not in git that need a backup copy: `data/clean/match_check.csv`,
  `data/reference/junaidtech_links.json` and `data/raw/competitors/live/`.
- `data/` is not in git, so Phase 8 must decide how a fresh clone gets its prepared data.

## Later
Ideas that are out of scope for now.
