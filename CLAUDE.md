# Dynamic Pricing & Demand Forecasting Engine

ML semester project. No submission, only a viva on Thursday morning, 31 Dec 2026. Code freeze:
Wednesday 30 Dec, 5 pm. One developer working with Claude Code.
Business setting: a simulated Faisalabad gaming accessories shop, selling over the counter
(POS) and online (cash on delivery). Product models and current prices are real (scraped);
demand patterns are calibrated on real Pakistani orders; sales are simulated.

Read before working:
- `docs/PLAN.md`: phases, gates, design decisions. The source of truth for scope.
- `docs/DATA_SPEC.md`: how the simulated data and its mess must look.
- `docs/PROGRESS.md`: what is done, measured results, open issues. Create it in Phase 0.

# Commands
- Install: `uv sync`
- Test: `uv run pytest -q`; one file: `uv run pytest tests/test_x.py -q`
- Lint: `uv run ruff check . --fix`, then `uv run ruff format .`
- Pipeline: `uv run python -m pricing.cli <scrape|calibrate|generate|clean|features|train|evaluate|optimize|all>`
- API: `uv run uvicorn pricing.api:app --reload`
- Dashboard: `uv run streamlit run dashboard/app.py`

Must work on Windows, macOS and Linux: use `pathlib`, no Makefile, no shell-only scripts.

# Rules that must not be broken
1. **Truth is sealed.** Only `src/pricing/simulate/`, `src/pricing/evaluate/` and `tests/`
   may read `data/truth/`. Cleaning, features, training, optimiser, API and dashboard must
   not. A test enforces this.
2. **Never tune the simulator to improve model results.** Its parameters freeze at the end
   of Phase 1B. If a gate fails, fix the pipeline or report the honest number.
3. **`data/raw/` is read-only** after generation. Cleaning writes to `data/clean/`.
4. **No silent row drops.** Each cleaning step logs rows in, changed, removed and the reason
   to `reports/cleaning_log.csv`.
5. **No random train/test splits.** Split by time only. The forecast is for the next week, so
   sales-based features use full past weeks only, up to the day before the target week.
6. **A missing SKU-day is not automatically zero sales.** It is zero demand, out of stock,
   shop closed or a missing export. Classify it before modelling.
7. **Report only numbers produced by code in this repo.** Prototype numbers in `docs/PLAN.md`
   are for guidance and must not appear in the report. This rule does not cover the dashboard.
8. **Scrape politely.** Follow robots.txt and site terms, at most 1 request every 3 seconds,
   once a day, only the pages named in `docs/PLAN.md`. If blocked, stop; never work around it. Do not commit scraped
   pages or `data/reference/` to a public repo.

# Conventions
- Python 3.11, type hints on public functions, code under `src/pricing/`.
- All tunable values live in `config/*.yaml`. One global seed: 42.
- Tables are Parquet, except `data/raw/`, which copies POS export formats.
- Money is in PKR. Dates in clean data are ISO, in Asia/Karachi time.
- Plain functions over class hierarchies. No database, message queue, Airflow, MLflow or
  deep learning. The scope is already full.

# Working style
- Work on one phase at a time. Do not start the next one without being asked.
- Finish a phase by running its gate, showing the real output, updating `docs/PROGRESS.md`
  and committing.
- If a gate cannot be met, stop and explain why. Do not weaken the test.
- I must defend this in a viva, so explain ML choices in simple words when you make them.
