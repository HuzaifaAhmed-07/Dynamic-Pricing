# Progress

| Phase | Status | Gate |
|---|---|---|
| 0 Setup | Done, 28 Dec 2026 | Passed |
| 1A Real prices and calibration | In progress: docs and config updated, no scraping yet | |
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

## Open issues
- With about 13,000 units, forecasts and elasticities will be noisier than in the first plan,
  most of all for fans and controllers.
- Work started on 28 Dec, about one day behind the schedule in `PLAN.md`.
- Instructor approval for simulated data: not confirmed yet.
- Docker was not found on the development laptop. It is needed for Phase 8.
- `data/` is not in git, so Phase 8 must decide how a fresh clone gets its prepared data.

## Later
Ideas that are out of scope for now.
