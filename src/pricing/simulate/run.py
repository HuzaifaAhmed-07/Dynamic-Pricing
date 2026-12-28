"""Generate the simulated shop: the true world, its operations and the answer key."""

from pathlib import Path

import pandas as pd

from pricing.config import load_config
from pricing.paths import RAW_DIR
from pricing.simulate.export import build_exports, write_exports
from pricing.simulate.products import load_products
from pricing.simulate.shop import Shop, run_shop
from pricing.simulate.truth import TRUTH_DIR
from pricing.simulate.world import CHANNELS, World, build_world

SIMULATED_FILES = (
    "pos/SalesReport_*.csv",
    "online/orders_export.csv",
    "inventory/stock_register.xlsx",
    "inventory/purchases.xlsx",
    "catalog/item_list.csv",
    "competitors/snapshots_*.csv",
)


def simulate(seed: int) -> tuple[World, Shop]:
    """Run the true world and the shop. The product list never depends on this seed."""
    settings, config = load_config("settings"), load_config("simulator")
    calendar, calibration = load_config("calendar"), load_config("calibration")
    products = load_products(config, settings["seed"])
    world = build_world(products, settings, config, calendar, calibration, seed)
    return world, run_shop(world, config, calibration, seed)


def daily_truth(world: World, shop: Shop) -> pd.DataFrame:
    """One row per day and product with everything the shop cannot see."""
    skus = world.products["sku"]

    def tall(values, name: str) -> pd.Series:
        return pd.DataFrame(values, index=world.days, columns=skus).stack().rename(name)

    columns = [tall(world.price, "price"), tall(world.cost, "cost")]
    columns.append(tall(world.reference, "reference_price"))
    for channel in CHANNELS:
        columns.append(tall(world.expected[channel], f"expected_{channel}"))
        columns.append(tall(world.demand[channel], f"demand_{channel}"))
    table = pd.concat(columns, axis=1).rename_axis(["date", "sku"]).reset_index()
    sales = shop.ledger[shop.ledger["kind"] == "sale"]
    sold = sales.pivot_table(
        index=["date", "sku"], columns="channel", values="quantity", aggfunc="sum", fill_value=0
    ).add_prefix("sold_")
    table = table.merge(sold.reset_index(), on=["date", "sku"], how="left")
    table = table.merge(shop.stock[["date", "sku", "short"]], on=["date", "sku"])
    table[["sold_counter", "sold_online"]] = (
        table[["sold_counter", "sold_online"]].fillna(0).astype(int)
    )
    table["status"] = "open"
    table.loc[table["short"], "status"] = "stockout"
    table.loc[table["date"].isin(world.days[world.closed]), "status"] = "closed"
    return table.drop(columns="short")


def write_truth(world: World, shop: Shop, daily: pd.DataFrame, folder: Path) -> None:
    """Save the answer key."""
    folder.mkdir(parents=True, exist_ok=True)
    world.products.to_csv(folder / "products.csv", index=False, lineterminator="\n")
    daily.to_parquet(folder / "daily.parquet", index=False)
    shop.ledger.to_parquet(folder / "ledger.parquet", index=False)
    shop.stock.to_parquet(folder / "stock.parquet", index=False)
    shop.purchases.to_parquet(folder / "purchases.parquet", index=False)


def clear_simulated(raw_dir: Path) -> None:
    """Delete files of an earlier simulation. Really scraped prices are never touched."""
    for pattern in SIMULATED_FILES:
        for path in raw_dir.glob(pattern):
            path.unlink()


def generate(seed: int, raw_dir: Path = RAW_DIR, truth_dir: Path = TRUTH_DIR) -> None:
    """Simulate the shop and write every file."""
    world, shop = simulate(seed)
    write_truth(world, shop, daily_truth(world, shop), truth_dir)
    clear_simulated(raw_dir)
    write_exports(build_exports(world, shop), raw_dir)
    print(f"Simulated {len(shop.ledger):,} ledger lines for {len(world.products)} products")


def run() -> None:
    """Entry point of `pricing.cli generate`."""
    generate(load_config("settings")["seed"])
