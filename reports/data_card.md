# Data card (simulated dataset)

Written by `python -m pricing.cli generate`. **All sales are simulated.** Product models and today's
prices are real; demand patterns come from a shopkeeper interview and real Pakistani orders;
elasticities, costs and stock are assumed.

- Period: 2024-12-01 to 2026-11-30 (730 days), closed on
  12 Eid days, 24 online sale days
- Products: 60 in 8 categories
- Units ordered: 14,434 (19.8 a day)
- Units in completed sales: 13,271
  (18.2 a day)

## Files
| source | files | data rows |
| --- | --- | --- |
| pos/ | 24 | 8622 |
| online/orders_export.csv | 1 | 6262 |
| inventory/stock_register.xlsx | 1 | 43080 |
| inventory/purchases.xlsx | 1 | 767 |
| catalog/item_list.csv | 1 | 60 |
| competitors/snapshots_*.csv | 24 | 86724 |

## Injected mess
POS formats (banner, subtotals, page numbers, two layouts) affect every file. Online times are all in
UTC and all online titles differ from the till's names.

| error_type | unit | base | configured | injected | measured |
| --- | --- | --- | --- | --- | --- |
| missing_export_day | days | 718 | 4 | 4 | 4 |
| void_bill | bills | 6402 | 0.70% | 45 | 0.70% |
| bill_discount | bills | 6402 | 10.00% | 640 | 10.00% |
| unlinked_return | returns | 93 | 50.00% | 46 | 49.46% |
| test_bill | bills | 6402 | 20 | 20 | 20 |
| power_cut_day | days | 718 | 12 | 12 | 12 |
| misc_item | lines | 7801 | 1.50% | 117 | 1.50% |
| missing_code | lines | 7801 | 4.00% | 312 | 4.00% |
| quantity_typo | lines | 7801 | 0.15% | 12 | 0.15% |
| rate_typo | lines | 7801 | 0.20% | 16 | 0.21% |
| wrong_amount | lines | 7801 | 0.50% | 39 | 0.50% |
| name_variant | lines | 7801 | 12.00% | 936 | 12.00% |
| lost_leading_zero | lines of the old till | 5130 | 5.00% | 256 | 4.99% |
| price_format | lines | 7801 | 8.00% | 624 | 8.00% |
| overlapping_file | files | 24 | 5 | 5 | 5 |
| windows_1252_file | files | 24 | 3 | 3 | 3 |
| scientific_barcode_file | files | 24 | 2 | 2 | 2 |
| wrong_stock | register rows | 43080 | 3.00% | 1292 | 3.00% |
| missing_snapshot_day | days | 730 | 10.00% | 73 | 10.00% |
| competitor_title | rows | 86724 | 8.00% | 6938 | 8.00% |

## Realism test, held-out group
Not used to set the simulator, except that units per order had been seen before the chance of a
second unit was chosen, so it is weak evidence. All rows are in `reports/realism.csv`.

| statistic | part | real | simulated | ratio | verdict | note |
| --- | --- | --- | --- | --- | --- | --- |
| units_per_order | mean | 1.159 | 1.169 | 1.009 | close | weak evidence: the real value had been seen before the simulator's chance of a second unit was chosen |
| units_per_order | share_with_one_unit | 0.899 | 0.856 | 0.952 | close | weak evidence: the real value had been seen before the simulator's chance of a second unit was chosen |
| top_20_percent_share | share | 0.776 | 0.492 | 0.634 | mismatch | a shop with 60 chosen products has no long tail of rarely sold ones; the marketplace had 2,236 SKUs |
| sku_day_bands | under 0.05 units a day: median_selling_day_share | 0.022 | 0.041 | 1.864 | mismatch | real products sell in bursts (own promotions, listings that come and go) that the simulator does not have, so our sales are easier to forecast than real ones |
| sku_day_bands | under 0.05 units a day: median_variability | 6.867 | 4.909 | 0.715 | mismatch | real products sell in bursts (own promotions, listings that come and go) that the simulator does not have, so our sales are easier to forecast than real ones |
| sku_day_bands | 0.05-0.1 units a day: median_selling_day_share | 0.054 | 0.069 | 1.278 | mismatch | real products sell in bursts (own promotions, listings that come and go) that the simulator does not have, so our sales are easier to forecast than real ones |
| sku_day_bands | 0.05-0.1 units a day: median_variability | 4.639 | 3.732 | 0.804 | close | real products sell in bursts (own promotions, listings that come and go) that the simulator does not have, so our sales are easier to forecast than real ones |
| sku_day_bands | 0.1-0.2 units a day: median_selling_day_share | 0.093 | 0.126 | 1.355 | mismatch | real products sell in bursts (own promotions, listings that come and go) that the simulator does not have, so our sales are easier to forecast than real ones |
| sku_day_bands | 0.1-0.2 units a day: median_variability | 3.551 | 2.786 | 0.785 | mismatch | real products sell in bursts (own promotions, listings that come and go) that the simulator does not have, so our sales are easier to forecast than real ones |

![Patterns](raw_patterns.png)
