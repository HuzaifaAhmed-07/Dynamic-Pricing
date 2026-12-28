# Dataset specification

The shop could not share its records for privacy reasons, so we build a **calibrated
simulation**: real products and prices, demand patterns measured from real Pakistani orders,
and simulation only for what nobody publishes. It must be **as messy as a real local POS
export**, with a sealed answer key.

The answer key is the advantage of simulating. With real data nobody knows the true price
elasticity or which rows were wrong. Here both can be scored.

## 0. Where each part comes from

| Part | Source | Type |
|---|---|---|
| Product list, brands, current prices, price gaps between shops | Our scraper on Pakistani gaming stores | Real |
| Weekday and monthly pattern, sale spikes, quantity per order, best-seller concentration, discount size, cancellation and refund rates, payment mix | Pakistan's Largest E-Commerce Dataset (2016 to 2018) | Measured from real data |
| Eid and Ramadan dates | `config/calendar.yaml` | Real |
| Price elasticity, unit cost, stock, counter sales, past competitor prices | Not public anywhere | Assumed, stated in the report |

### Reference dataset
Kaggle: `zusmani/pakistans-largest-ecommerce-dataset`. Download it by hand (free account) into
`data/reference/`. Check its licence on the page. Do not commit it or republish it.

It has order lines with status, date, SKU, price, quantity, discount, category, payment method
and customer id. It has **no cost, stock, competitor price or counter sales**, it is not
gaming-specific, and it is 8 to 10 years old. So copy its **shapes and ratios, never its price
levels**.

Known traps: many completely blank rows and columns, junk values, one order spread over several
rows, and large sale-day spikes. Use Computing only (15,933 order lines, 2,236 SKUs).
Report the row count used for every number.

### Calibration output
`src/pricing/calibrate/` writes `config/calibration.yaml`. Each entry has: value, source,
category, number of rows, and method. Any value we chose ourselves is marked `assumed`.

### How the patterns are measured
- **Sale spikes** are days with more than 3 times the median daily order lines of the 91 days
  around them. They are measured on their own and left out of the weekday and monthly patterns.
- **Monthly pattern:** remove the overall growth trend first, then measure the months. Only about
  two years exist (Jul 2016 to Aug 2018), so each month is seen two or three times.
- **Eid moves** about 11 days earlier each year, so it can sit in different months. Leave out the
  14 days before and 3 days after each Eid when measuring months, and also report the result with
  them included. The size of the Eid effect in our simulator is `assumed`.
- **Cancelled** and **refunded/returned** are two separate rates, each given for sale days and for
  normal days. They apply to **online orders only, never to counter sales**. Our online shop is
  cash on delivery, so we look at the rates measured on COD orders.

### Shopkeeper interview (figures supplied by the project owner, 28 Dec 2026)
Where the interview and Kaggle disagree, **the interview wins**:
| Value | Used in the simulator | Kaggle | Status |
|---|---|---|---|
| Items a day | 18 **completed** sales; orders placed are higher | none | interview |
| Online cancelled | 12% | 12% on COD | measured |
| Online refused or returned | 5% | 28% on COD | assumed: between the interview and Kaggle |
| Counter returns | 1% of counter lines | none | interview |
| August and September | 1.5 times a normal month, both channels | 0.94 and 0.65 | interview |
| Other months, counter | flat | not used | interview |
| Other months, online | Kaggle months at half strength | full strength | June at full strength (1.37) would rival the peak |
| Online sale days | 12 a year at 3 times normal | 40 a year at 6 times | assumed |
| Payment | cash on delivery only | 34% COD | assumed; left out of the realism test |

`reports/realism.csv` reports each of these gaps.

### Realism test
Split the measured statistics into two groups **before** simulating:
- **Fitted:** weekday pattern, monthly pattern, sale spikes, discount size, cancelled rate,
  refunded/returned rate, payment mix.
- **Held out:** quantity per order, share of sales from the top 20% of SKUs, day-to-day
  variability, share of SKU-days with no sales. Never use these to set parameters.

**Volume matching (fixed on 28 Dec 2026, before Phase 1B).** A slow seller has more zero-sales
days and jumpier sales than a fast one, whatever the shop. So zero-sales days and day-to-day
variability are compared only at similar average daily sales:
1. Use simulated **online** sales only, because the real data is online only. Leave out sale spikes
   on both sides.
2. For each real SKU, count days from its first to its last sale, and require at least 90 days.
   Treat simulated SKUs the same way.
3. Put SKUs in bands of average units per day: under 0.05, 0.05-0.1, 0.1-0.2, 0.2-0.4, 0.4 and over.
   Compare medians inside each band, never across bands.
4. A band needs at least 20 real SKUs and 5 simulated ones. If the usable bands cover less than
   half of the simulated SKUs, compare at **category-day level** instead and say so: real Computing
   sales per day against simulated online sales per day, with variability divided by the mean.
5. `reports/realism.csv` records the band, the number of SKUs on each side and the level used.

`reports/realism.csv` compares simulated online orders with the real data on both groups. The
held-out group is the honest evidence. Report mismatches and explain them; do not hide them.

## 1. Three layers

| Layer | Folder | Contents |
|---|---|---|
| Truth | `data/truth/` | True demand, true elasticities, clean sales ledger, log of every injected error |
| Raw | `data/raw/` | What the shop would hand over: messy exports |
| Clean | `data/clean/` | What our cleaning code recovers from raw alone |

Build order: simulate the true world, simulate shop operations, export, then corrupt.
Corruption must be a separate step from simulation.

## 2. The simulated shop

- A gaming accessories shop with an invented name. **60 real product models in
  8 categories**, 1 Dec 2024 to 30 Nov 2026 (730 days).
- The 60 products were chosen once and are saved in `config/shop_products.csv`, which is in git. The
  daily scrape can change the matches, so they are never chosen again.
- **Choose the 60 products only from `data/clean/competitor_matches.csv`.** Models dropped for a
  price gap over 1.7 times, and used, open box or refurbished items, are already gone from it.
- Two channels: counter (about 60% of units) and online COD (about 40%).
- **18 completed sales a day in total, counter plus online**, so about 13,000 units over the two years: about
  11 a day at the counter and 7 online. Roughly 75% of SKU-days have zero sales (an estimate, not
  a target), which is normal for a small shop.
- Values we chose ourselves are in `config/simulator.yaml`, all marked `assumed`. Only `simulate`,
  `evaluate` and tests may read that file, because it holds the true elasticities.
- Three competitors called A, B and C. **A SKU may have only one competitor price.** Record the
  number of stores per SKU (`n_stores`) and never fill in a missing store. Their **current** price
  levels come from scraped stores, using the lowest price over a model's colours. Their **past** prices are simulated, so never label simulated history with a real shop's name.

| Category | SKUs | Share of units | Elasticity (mean) | Matching margin | Demand pattern |
|---|---|---|---|---|---|
| Mouse pads | 10 | 24% | -2.2 | 45% | Follows mice |
| Mice | 12 | 24% | -3.4 | 29% | Steady, Eid money |
| Headsets | 8 | 11% | -3.2 | 31% | Steady |
| Keyboards | 8 | 10% | -3.6 | 28% | Steady |
| USB drives | 6 | 10% | -3.0 | 33% | Steady |
| Controllers | 6 | 7% | -4.0 | 25% | Eid and school holidays |
| Fans | 5 | 7% | -2.8 | 36% | Summer |
| RAM | 5 | 7% | -4.0 | 25% | Steady, price shock |

Everything in this table is **assumed**. "Fans" means PC cooling fans.

**Why margin and elasticity are linked.** For constant elasticity e, the profit-maximising
margin is 1/|e|. If they are set independently, the best price is always at a guardrail and
the optimiser has nothing to find. After linking them, mis-price each SKU by a random amount
(sd 8%, limited to 15%). Those errors are what the engine should discover.

### Supply price shock: RAM and USB drives
RAM prices surged in the real market from late 2025. Simulate it as a **cost shock** that hits our
shop and all competitors:
- **RAM:** cost stays flat until Oct 2025, then climbs to about 2.25 times (allowed range 2 to 2.5)
  by Nov 2026. **USB drives:** a milder rise, to about 1.3 times.
- The shop's price follows its cost late, as with other cost changes. The reference price in the
  demand formula moves with the shock, because every shop becomes dearer together.
- Demand falls a little as the whole market gets dearer: market price ratio to the power -0.5.
- The sizes and dates are assumed until a source is cited in the report.

RAM sales are forecast like any other product. RAM is **left out of elasticity estimation and price
optimisation**, because its price moved for one shared reason at one time, so price and time cannot
be separated. The engine returns HOLD with the reason "supply price shock". USB drives stay in.

### Demand
Expected units = SKU base level x weekday x season x event x slow random trend
x (price / reference price)^e x (competitor price / reference price)^0.8

Then draw units from a negative binomial (dispersion about 4) and cap them by stock on hand.

Do not make it too clean, or a constant-elasticity model wins only because it matches the
generator:
- vary elasticity by SKU around the category mean (sd 0.15);
- add an extra drop in demand when our price is over 10% above the cheapest competitor;
- make online customers more price-sensitive than counter customers.

### Prices
- Change every 10 to 35 days per SKU. Most changes are random and small (sd about 7%). Without
  this independent variation, elasticity cannot be learned.
- **Raise prices up to about 7% in the 14 days before Eid, when demand is also high.** This is
  a deliberate trap: a naive model concludes that higher prices do not hurt sales.
- Current price levels match the scraped market; earlier prices are built backwards from them.
- Costs step upward occasionally with the exchange rate, and prices follow late.
- Counter customers bargain. Store the listed rate and the discount separately.

### Calendar (Pakistan), stored in `config/calendar.yaml`
| Event | 2025 | 2026 |
|---|---|---|
| Ramadan starts | 2 Mar | 19 Feb |
| Eid ul Fitr | 31 Mar | 21 Mar |
| Eid ul Adha | 7 Jun | 27 May |

Also include: shorter Friday hours, closure on Eid days, wedding season (Nov to Feb), a
start-of-month salary effect, 14 August, and 11.11 sales. Closed days and online sale days are listed
in the calendar file, so the models may use them.

### Stock
Reorder by simple rules with late deliveries, giving 3 to 6 stock-outs per SKU over two years.
Record true demand on those days in truth; the shop only sees zero or partial sales.

## 3. Raw files

```
data/raw/
  pos/SalesReport_Dec-2024.csv ... SalesReport_Nov-2026.csv   (24 monthly exports)
  online/orders_export.csv
  inventory/stock_register.xlsx
  inventory/purchases.xlsx
  catalog/item_list.csv
  competitors/snapshots_YYYY-MM.csv      (simulated history)
  competitors/live/YYYY-MM-DD/<store>.csv (really scraped; saved only when all pages finish)
```

**POS columns until Feb 2026:** Bill No, Date, Time, Item Code, Item Name, Qty, Rate, Disc,
Amount, Payment, Salesman.
**From Mar 2026 the shop "upgraded its software":** InvoiceNo, InvoiceDateTime, Barcode,
Description, Quantity, UnitPrice, DiscPct, NetTotal, PayMode, User.

**Stock register:** one closing count per product and open day, no column of units sold. Phase 2 may use
it **only to find stock-outs**, never to work out sales, because the difference between two counts
would reveal them without any cleaning.

**Privacy:** no customer names, phone numbers or addresses, even fake ones. Use a token such
as `CUST-0412`. Salesmen are `S1` to `S4`.

## 4. Injected mess

Log each injected error in `data/truth/error_log.csv` with a stable internal row id, the file,
error type, original value and corrupted value. Internal ids must never appear in raw files.
Set the rates in `config/mess.yaml`.

### File and format
| Problem | Rate |
|---|---|
| Shop name banner and blank rows above the header | Every POS file |
| Daily subtotal rows and "Page x of y" rows inside the data | Every POS file |
| Date format changes: DD/MM/YYYY, then DD-Mon-YY after the upgrade | By period |
| Rates written as `Rs. 1,250`, `1250/-`, `1,250.00` | 8% |
| Mixed encodings (UTF-8 and Windows-1252) | 3 files |
| Item codes lose leading zeros; barcodes in scientific notation | 5%; 2 files |

### Human entry
| Problem | Rate |
|---|---|
| Item name variants (`Redragon M711 Cobra`, `RED DRAGON M711 MOUSE`, `cobra mouse rgb`) | 12% |
| Missing item code but name present | 4% |
| Generic `MISC ITEM` lines, impossible to identify | 1.5% |
| Quantity typo (10 entered as 100) | 0.15% |
| Rate typo (missing or extra zero) | 0.2% |
| Test bills (`TEST`, Rs. 1) | About 20 bills |
| Amount not equal to Qty x Rate - Disc | 0.5% |

### Shop process
| Problem | Rate |
|---|---|
| Counter returns as negative quantity, half with no link to the original bill | 1% |
| Voided bills kept, followed by a corrected copy | 0.7% |
| Exact duplicates from overlapping month exports | 1 to 2 days in 5 files |
| Power cut: bills entered the next morning with the wrong date | 12 days |
| Export missing completely | 4 separate days |
| Bargain discount applied to the whole bill, not the line | 10% of bills |

### Other sources
| Problem | Rate |
|---|---|
| Online timestamps in UTC while the POS is in Pakistan time | All |
| Online orders cancelled, or refunded/returned (two rates, by sale and normal day), status updated days later | 12% and 5%, see section 0 |
| Online titles differ from POS item names | All |
| Shelf count too low or negative, and jumps after stock-takes | 3% of rows |
| Competitor snapshots missing on some days | 10% |
| Competitor title or pack size does not match ours | 8% |

## 5. Checks before the data is frozen

1. The same seed gives byte-identical CSV files, and identical cell values in XLSX files.
2. The raw files alone never reveal truth: no internal ids, no "true demand" columns.
3. Before corruption, bills and orders add up exactly to the truth ledger.
4. Injected error rates are within 20% of the configured rates. With about 13,000 units the rare
   errors are only a few dozen rows, so inject an exact count (rate x rows), not a random one.
5. Weekday, Eid and seasonal patterns are visible in a plot of the raw data.
6. `reports/realism.csv` exists and its mismatches are explained.
7. A person opening a POS file in Excel finds it believable. **Do this check yourself.**

After this, the simulator is frozen (rule 2 in `CLAUDE.md`).
