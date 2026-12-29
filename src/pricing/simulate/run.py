"""Generate the simulated shop: the true world, its operations and the answer key."""

import sys
from pathlib import Path

import pandas as pd

from pricing.config import load_config
from pricing.evaluate.realism import compare
from pricing.paths import RAW_DIR, REPORTS_DIR
from pricing.simulate.corrupt import Mess, corrupt
from pricing.simulate.export import build_exports, write_exports
from pricing.simulate.products import load_products
from pricing.simulate.report import fingerprints, plot_patterns, write_data_card
from pricing.simulate.shop import Shop, run_shop
from pricing.simulate.truth import TRUTH_DIR
from pricing.simulate.world import CHANNELS, World, build_world

MANIFEST = REPORTS_DIR / "data_manifest.csv"
SIMULATED_FILES = (
    "pos/SalesReport_*.csv",
    "online/orders_export.csv",
    "inventory/stock_register.xlsx",
    "inventory/purchases.xlsx",
    "catalog/item_list.csv",
    "competitors/snapshots_*.csv",
)


def simulate(seed: int, scenario: dict | None = None) -> tuple[World, Shop]:
    """Run the true world and the shop. The product list never depends on this seed."""
    settings, config = load_config("settings"), load_config("simulator")
    calendar, calibration = load_config("calendar"), load_config("calibration")
    products = load_products(config, settings["seed"])
    world = build_world(products, settings, config, calendar, calibration, seed, scenario)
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


def generate(
    seed: int, raw_dir: Path, truth_dir: Path, scenario: dict | None = None
) -> tuple[World, Shop, Mess]:
    """Simulate the shop, corrupt its exports and write every file."""
    world, shop = simulate(seed, scenario)
    products, days_open = world.products, world.days[~world.closed]
    mess = corrupt(build_exports(world, shop), products, days_open, load_config("mess"), seed)
    daily = daily_truth(world, shop)
    # Lost for the counter only: online orders of that day are in another file.
    lost = mess.log.loc[mess.log["error_type"] == "missing_export", "original"].unique()
    daily["pos_export_missing"] = daily["date"].isin(pd.to_datetime(lost))
    write_truth(world, shop, daily, truth_dir)
    mess.log.to_csv(truth_dir / "error_log.csv", index=False, lineterminator="\n")
    mess.pos_lines.to_parquet(truth_dir / "pos_lines.parquet", index=False)
    clear_simulated(raw_dir)
    write_exports(mess.exports, raw_dir, mess.pos_files)
    return world, shop, mess


def run() -> int:
    """Entry point of `pricing.cli generate`."""
    frozen = load_config("simulator")["frozen"]
    if frozen and any(any(RAW_DIR.glob(pattern)) for pattern in SIMULATED_FILES):
        print("The dataset is frozen and already exists. Nothing was changed.", file=sys.stderr)
        return 1
    world, shop, mess = generate(load_config("settings")["seed"], RAW_DIR, TRUTH_DIR)
    hashes = fingerprints(RAW_DIR, SIMULATED_FILES)
    if frozen:  # rebuilding on another computer: it must be the same dataset
        if not hashes.equals(pd.read_csv(MANIFEST)):
            print(f"The rebuilt files differ from {MANIFEST.name}.", file=sys.stderr)
            return 1
        print("Rebuilt the frozen dataset; every file matches.")
        return 0
    REPORTS_DIR.mkdir(exist_ok=True)
    hashes.to_csv(MANIFEST, index=False, lineterminator="\n")
    realism = compare(shop.ledger, world.days, world.sale_day)
    realism.to_csv(REPORTS_DIR / "realism.csv", index=False, lineterminator="\n")
    pos, online = mess.exports.pos, mess.exports.online
    plot_patterns(pos, online, world, REPORTS_DIR / "raw_patterns.png")
    write_data_card(world, shop.ledger, mess, realism, REPORTS_DIR / "data_card.md")
    print(f"Wrote {len(hashes)} raw files with {len(mess.log):,} logged errors")
    print(realism.drop(columns="note").to_string(index=False))
    return 0
