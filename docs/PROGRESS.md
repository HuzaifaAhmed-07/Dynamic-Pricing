# Progress

| Phase | Status | Gate |
|---|---|---|
| 0 Setup | Done, 28 Dec 2026 | Passed |
| 1A Real prices and calibration | Done, 28 Dec 2026 | Passed |
| 1B Simulated dataset | | |
| 2 Cleaning | | |
| 3 Exploration and features | | |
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
- `payment_mix` was measured as 66% prepaid and 34% COD, but our online shop is COD only. **To decide
  in 1B:** leave it out of the realism comparison and say why, or allow some prepaid orders.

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
