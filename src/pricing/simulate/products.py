"""Choose the shop's products from the matched competitor models.

The choice is made once and saved in config/shop_products.csv. Matching changes with every daily
scrape, so choosing again would silently change the simulated shop.
"""

import re
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from pricing.paths import CLEAN_DIR, CONFIG_DIR
from pricing.simulate.rng import stream

PRODUCTS_FILE = CONFIG_DIR / "shop_products.csv"
STORES = ("junaidtech", "techarc", "techmatched")
PRICE_COLUMNS = [f"{store}_price" for store in STORES]

# Words a shopkeeper would not type on a till.
FILLER = re.compile(
    r"\b(gaming|wireless|wired|bluetooth|desktop|memory|dram|kit|premium|edition|dual channel|"
    r"for|with|and|the|usb flash drive|flash drive|tri mode|tri-mode|high performance)\b",
    re.IGNORECASE,
)


def short_name(model: str, limit: int = 34) -> str:
    """The name as typed in the shop's till: no filler words, cut at a whole word."""
    text = re.sub(r"[–—]", "-", model)
    text = FILLER.sub(" ", re.split(r",| - |\|", text)[0])
    text = re.sub(r"[^\w\s./+()-]", " ", text)
    words = text.split()
    while len(" ".join(words)) > limit:
        words.pop()
    return " ".join(words).strip(" -(")


def make_barcode(category_number: int, digits: int) -> str:
    """A 13 digit code from the range reserved for a shop's own labels, with its check digit."""
    body = f"20{category_number:02d}{digits:08d}"
    total = sum(int(d) * (3 if i % 2 else 1) for i, d in enumerate(body))
    return f"{body}{-total % 10}"


def choose_products(
    matches: pd.DataFrame, categories: dict[str, dict[str, Any]], rule: dict[str, Any], seed: int
) -> pd.DataFrame:
    """Pick models sold by several stores first, then fill up with single-store models."""
    rng = stream(seed, "products")
    price = matches[PRICE_COLUMNS].min(axis=1)
    by_category = price.groupby(matches["category"])
    low, high = (by_category.transform("quantile", q) for q in rule["price_quantiles"])
    usable = matches[price.between(low, high)]

    chosen = []
    for number, (category, wanted) in enumerate(categories.items(), start=1):
        pool = usable[usable["category"] == category].sort_values("model_id")
        shared = pool[pool["n_stores"] >= 2]
        single = pool[pool["n_stores"] == 1]
        need = wanted["skus"]
        picks = shared.iloc[rng.permutation(len(shared))[:need]]
        extra = single.iloc[rng.permutation(len(single))[: need - len(picks)]]
        group = pd.concat([picks, extra])
        if len(group) < need:
            raise ValueError(f"{category}: only {len(group)} usable models, {need} needed")
        codes = np.sort(rng.choice(np.arange(1, 100), need, replace=False))
        group = group.assign(
            sku=[f"0{number}{code:02d}0" for code in codes],
            barcode=[make_barcode(number, int(d)) for d in rng.integers(0, 10**8, need)],
        )
        chosen.append(group)

    products = pd.concat(chosen, ignore_index=True)
    products["pos_name"] = products["model"].map(short_name)
    urls = [f"{store}_url" for store in STORES]
    columns = ["sku", "barcode", "category", "pos_name", "model", "n_stores"]
    return products[[*columns, *PRICE_COLUMNS, *urls]]


def check_products(products: pd.DataFrame, categories: dict[str, dict[str, Any]]) -> None:
    """Stop if the saved list does not describe the shop in config/simulator.yaml."""
    counts = products["category"].value_counts().to_dict()
    if counts != {name: c["skus"] for name, c in categories.items()}:
        raise ValueError(f"shop_products.csv has the wrong number of products: {counts}")
    for column in ("sku", "barcode", "pos_name", "model"):
        if products[column].duplicated().any() or products[column].isna().any():
            raise ValueError(f"shop_products.csv: {column} must be filled in and unique")
    if not (products[PRICE_COLUMNS].notna().sum(axis=1) == products["n_stores"]).all():
        raise ValueError("shop_products.csv: n_stores does not match the prices")


def load_products(config: dict[str, Any], seed: int, path: Path = PRODUCTS_FILE) -> pd.DataFrame:
    """Return the saved product list, choosing and saving it the first time only."""
    if not path.exists():
        matches = pd.read_csv(CLEAN_DIR / "competitor_matches.csv")
        products = choose_products(matches, config["categories"], config["product_choice"], seed)
        products.to_csv(path, index=False, lineterminator="\n", encoding="utf-8")
    products = pd.read_csv(path, dtype={"sku": str, "barcode": str})
    check_products(products, config["categories"])
    return products
