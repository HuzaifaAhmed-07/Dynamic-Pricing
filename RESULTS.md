# Results on one page

**Problem.** Recommend a weekly price for 60 gaming accessories from messy sales exports, and avoid
advice that the data does not support.

**Data.** Two years of sales data (1 Dec 2024 to 30 Nov 2026), created for this project, as agreed with
the instructor. Product models and collected store prices are real. Because the data was made with
known price effects, the results below can be checked against the right answers.

## Cleaning (`cleaning_score.csv`)

| Check | Result | Limit |
|---|---|---|
| Total units, unnamed items left out | 0.36% too low | within 1% |
| Lines matched to the correct product | 13,946 of 13,946 | at least 97% |
| Exact duplicates left | 0 of 104 | 0 |
| Genuine rows deleted by mistake | 0 of 7,801 | below 0.5% |
| Stock-outs | precision 83%, recall 95% | reported only |

## Forecast for the next week (`forecast_scores.csv`)

Total error as a share of units sold (WAPE). Lower is better. The noise limit is the error of a forecast
that knows the true average demand.

| Period | Last week | 4-week average | Random Forest | Boosting (used) | Noise limit |
|---|---|---|---|---|---|
| Validation, 4 folds | 0.744 | 0.627 | 0.590 | 0.585 | 0.530 |
| **Final 9 weeks, unseen** | 0.733 | 0.625 | 0.592 | **0.553** | 0.475 |

Both models beat the 4-week average in all 4 folds. In the final weeks boosting forecast 9% too much.

## Effect of price (`elasticity_scores.csv`, `elasticity_summary.csv`)

Elasticity -3 means that a 1% higher price lowers demand by about 3%.

| Method | Average error | 95% intervals that hold the right value |
|---|---|---|
| Price only | 1.001 | 5 of 7 |
| **With controls (used)** | **0.547** | 7 of 7 |
| With controls, last seen price | 0.386 | 7 of 7 |
| Read from the Random Forest | 2.033 | 0 of 7 |

**Our target was at most 0.5, so this check failed.** The estimates are too steep by 0.39 on average. The
version was chosen before scoring and was not changed afterwards.

## Profit (`pricing_comparison.csv`, `pricing_seeds.csv`)

Change in profit against keeping current prices, in the final 9 weeks. The second column repeats the test on
10 other datasets made in the same way.

| Method | This dataset | 10 others: average | Worst | Best | Losses |
|---|---|---|---|---|---|
| Cost plus the usual markup | +4.56% | +3.42% | +1.90% | +4.92% | 0 of 10 |
| Random Forest tries every price | +2.95% | +0.57% | -0.43% | +1.51% | 3 of 10 |
| **Our engine** | **+2.19%** | **+2.01%** | -0.26% | +4.20% | 1 of 10 |
| Best possible | +5.44% | +4.42% | +2.96% | +5.42% | 0 of 10 |

**Cost plus a fixed markup beats our engine here.** In this data the usual markup is already close to the best
one. We therefore tested two other cases, designed after seeing this result (`wrong_assumptions.csv`):

| Average of 10 datasets | Cost plus | Our engine | Our engine is better in |
|---|---|---|---|
| Usual markups are wrong | +3.45% | **+4.49%** | 7 of 10 |
| Demand follows a straight line | +6.68% | +3.17% | 0 of 10 |

The engine helps when the usual markup is wrong. No price limit was broken in any test.

## Check on real orders (`real_data_*.csv`)

The same code on 544,843 order lines of Pakistan's Largest E-Commerce Dataset (Kaggle, 2016 to 2018):
- **The forecast is weak.** Boosting has an error of 1.232 in the final 9 weeks, better than the 4-week
  average (1.386) but worse than forecasting zero, which scores 1. That data has no stock or competitor prices.
- **The price effects are believable but not proven.** Demand falls with price in all 11 categories, on average
  -3.28. This is probably too steep, because price cuts there often come with advertising.

## Limits

The sales data was created for this project, so these gains are not a promise for a shop: that needs a live
price trial. We made both the data and the method, which can flatter the results. Products are priced one at a
time, competitors do not react, and RAM is forecast but not priced because of a supply shock.
