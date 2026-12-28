# Progress

| Phase | Status | Gate |
|---|---|---|
| 0 Setup | Done, 28 Dec 2026 | Passed |
| 1A Real prices and calibration | Built, 28 Dec 2026 | Waiting for the 20-match hand check |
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

## Phase 1A: decisions so far (28 Dec 2026)
- Shop is now 60 SKUs in 8 categories and 18 items a day. RAM is forecast but never priced.
- Match gate lowered from 40 to 25 models found in at least 2 stores, because of the smaller range.
- Calibration uses Computing only, with sale spikes measured separately.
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
- Models found in at least 2 stores: 125, and 37 of those are in all 3 (gate: 25).
- By category: mice 30, keyboards 24, headsets 15, RAM 14, controllers 12, fans 11, USB drives 11,
  mouse pads 8.
- Computing order lines: 15,902 used, 31 removed for having no price.

### Known limits
- Every listing seen was in stock. The stores seem to hide sold-out products, so a product that
  disappears may be out of stock or discontinued.
- Techarc's server timed out twice today. Timeouts are retried after 30, 60 and 120 seconds.
- Matching prefers missing a match to making a wrong one. Vague names stay unmatched.
- Mouse pads have only 8 matched models for 10 planned SKUs, so at least 2 pads will have one
  competitor price.
- Month factors depend on how sale days are defined: November is 1.11 with a 29-day window and 0.97
  with the 91-day window we use. Two years are too few to be sure of any month.
- Only 20 real SKUs sell 0.2 units a day or more, split over two bands of 15 and 5. Both are below
  the 20-SKU minimum, so those bands cannot be used in the realism test.

### Notes for Phase 1B
- Our online channel is cash on delivery, so use `cancelled_rate_cod` and
  `refunded_or_returned_rate_cod`. Over all payment types the cancelled rate is about three times
  higher.
- Use only entries with `group: fitted` to set parameters.

## Open issues
- With about 13,000 units, forecasts and elasticities will be noisier than in the first plan,
  most of all for fans and controllers.
- Work started on 28 Dec, about one day behind the schedule in `PLAN.md`.
- Instructor approval for simulated data: not confirmed yet.
- Docker was not found on the development laptop. It is needed for Phase 8.
- `data/` is not in git, so Phase 8 must decide how a fresh clone gets its prepared data.

## Later
Ideas that are out of scope for now.
