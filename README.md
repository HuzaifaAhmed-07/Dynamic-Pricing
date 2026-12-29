# Dynamic pricing and demand forecasting

A machine learning project for gaming accessories. It cleans messy sales exports, forecasts next
week's sales of 60 products, estimates how demand reacts to price, and recommends a price for each
product within business limits. The results are on one page in [RESULTS.md](RESULTS.md).

**About the data.** The sales data was created for this project, as agreed with the instructor. It
does not come from a shop. The product models are real, and so are the store prices in
`reports/store_prices.csv`, which were collected from three online stores.

## Quick start

You need [Git](https://git-scm.com) and [uv](https://docs.astral.sh/uv/), which installs Python 3.11
and all packages. Run every command in the project folder. It works on Windows, macOS and Linux.

```
uv sync
uv run streamlit run dashboard/app.py
```

The data and the trained models are included, so the dashboard and the API work at once.

| What | Command |
|---|---|
| Dashboard | `uv run streamlit run dashboard/app.py`, then open http://localhost:8501 |
| API | `uv run uvicorn pricing.api:app`, then open http://localhost:8000/docs |
| Tests | `uv run pytest -q` (about 4 minutes; 2 tests are skipped, because saved store pages are not included) |

## Run the pipeline again

Each step reads the files of the step before it. Together they take about 3 minutes, and give the
same results as the saved files.

| Step | Command | Writes |
|---|---|---|
| 1. Clean | `uv run python -m pricing.cli clean` | `data/clean/`, cleaning log |
| 2. Features | `uv run python -m pricing.cli features` | `data/clean/features.parquet` |
| 3. Train | `uv run python -m pricing.cli train` | `models/`, and prints the forecast errors |
| 4. Optimise | `uv run python -m pricing.cli optimize` | `reports/recommendations.csv` |

Restart the API and the dashboard afterwards: they read the files once, at the start.

**Store prices.** `uv run python -m pricing.cli scrape` collects today's prices from the three stores
and updates `reports/store_prices.csv`. It needs the internet, waits 3 seconds between requests and
should run at most once a day. `uv run python -m pricing.cli all` runs this step and then the four
above.

**Check on real orders.** Download `zusmani/pakistans-largest-ecommerce-dataset` from Kaggle, put the
CSV file in `data/reference/`, and run `uv run python -m pricing.real_data` (about 80 seconds). The
file is not included. The saved results are in `reports/real_data_*.csv`.

## How it works

1. **Clean:** remove junk rows and duplicates, repair typing errors, match typed names to products, and
   mark days that were closed, out of stock or missing. Every change is logged.
2. **Forecast:** units per product for the next week, with gradient boosting. It is compared with a
   Random Forest and two simple averages. Data is split by time only, never at random.
3. **Price effect:** a Poisson regression per category, with Eid, sale days and competitor prices as
   controls.
4. **Optimise:** try prices around today's and keep the most profitable one that respects the limits on
   margin, price change, competitor gap, stock and past prices. When the evidence is weak, the advice is
   HOLD.

## Folders

| Folder | Contents |
|---|---|
| `config/` | All settings |
| `data/raw/` | Sales, stock, purchase and competitor files, as exported |
| `data/clean/` | Cleaned tables and the feature table |
| `src/pricing/` | `scrape`, `clean`, `features`, `models`, `optimize`, the shared `service.py`, the API and the check on real orders |
| `dashboard/` | Streamlit dashboard with three pages |
| `models/` | Trained models, forecasts and metrics |
| `notebooks/` | Six charts that explain the features |
| `reports/` | Logs, scores and recommendations |
| `tests/` | Automatic tests |

These reports compare the results with the price effects and sales the data was made with. The code
that wrote them is not part of this version, so they are kept as saved results: `cleaning_score.csv`,
`elasticity_scores.csv`, `elasticity_summary.csv`, the noise limit in `forecast_scores.csv`,
`pricing_comparison.csv`, `pricing_seeds.csv` and `wrong_assumptions.csv`.

## Limitations

- The sales data was created for this project, so the results show that the method works, not that it
  would raise a shop's profit. That would need a live price trial.
- Competitors do not react to our prices, and products are priced one at a time.
- RAM is forecast but not priced: its price moved with one supply shock.
- This is a prototype, without login, monitoring or automatic retraining.
