"""Collect current prices from real stores (Phase 1A)."""

from pricing.paths import REPORTS_DIR

# The latest price of our own products only. In git, unlike the scraped files, so that the API and
# the dashboard show the same prices on every computer. Here so they need not load the scraper.
STORE_PRICES_FILE = REPORTS_DIR / "store_prices.csv"
