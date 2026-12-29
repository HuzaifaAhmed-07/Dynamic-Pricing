"""The API and the shared service: on small made-up outputs, then on the real saved ones."""

import json

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from pricing import service
from pricing.api import app
from pricing.config import load_config
from pricing.paths import CONFIG_DIR, REPORTS_DIR

JSON = {"Content-Type": "application/json"}
ENDPOINTS = {
    ("get", "/health"), ("get", "/products"), ("post", "/forecast"),
    ("get", "/elasticity/{sku}"), ("post", "/optimize"), ("get", "/competitors/{sku}"),
}  # fmt: skip


def product(sku: str, category: str, **changes) -> dict:
    base = {
        "sku": sku, "name": f"Product {sku}", "category": category,
        "week_start": pd.Timestamp("2026-12-01"), "forecast_day": pd.Timestamp("2026-11-30"),
        "price": 3000.0, "unit_cost": 1500.0, "n_stores": 2, "competitor_price": 3000.0,
        "open_days": 7, "units_per_week": 3.5, "stock": 50.0, "stock_known": True,
        "lowest_seen": 2000.0, "highest_seen": 4000.0, "delivered_share": 0.9,
        "price_changes": 25, "elasticity": -4.0, "elasticity_high": -2.5, "excluded_reason": "",
    }  # fmt: skip
    return base | changes


PRODUCTS = [
    product("01000", "mouse_pads"),
    product("02000", "mice", stock=np.nan, stock_known=False, n_stores=0, competitor_price=np.nan),
    product("03000", "headsets", unit_cost=2400.0),
    product("08000", "ram", elasticity=np.nan, elasticity_high=np.inf,
            excluded_reason="supply price shock"),
]  # fmt: skip


@pytest.fixture
def client(tmp_path, monkeypatch):
    """The API on a tiny shop, so these tests run without the real data."""
    files = {
        "INPUTS_FILE": "inputs.parquet", "ELASTICITY_FILE": "elasticity.parquet",
        "METADATA_FILE": "metadata.json", "METRICS_FILE": "metrics.json", "LINKS_FILE": "links.csv",
    }  # fmt: skip
    for name, file in files.items():
        monkeypatch.setattr(service, name, tmp_path / file)
    monkeypatch.setattr(service, "SCRAPED_DIR", tmp_path / "live")
    pd.DataFrame(PRODUCTS).to_parquet(service.INPUTS_FILE)
    pd.DataFrame(
        [
            {"version": version, "category": category, "estimate": value, "low": -5.5, "high": -2.5}
            for version, value in (("main", -4.0), ("other", -9.0))
            for category in ("mouse_pads", "mice")
        ]
    ).to_parquet(service.ELASTICITY_FILE)
    service.METADATA_FILE.write_text(
        json.dumps({"main_elasticity": "main", "trained_on": {"last_week": "2026-09-22"}})
    )
    row = {"view": "all", "model": "boosting"}
    service.METRICS_FILE.write_text(json.dumps({"forecast": [
        row | {"period": "validation", "wape": 0.1, "bias": 0.0},
        row | {"period": "final 9 weeks", "wape": 0.5, "bias": 0.1},
    ]}))  # fmt: skip
    pd.DataFrame(
        [("01000", "techarc", "u1"), ("01000", "techmatched", "u2"), ("01000", "junaidtech", "u3"),
         ("02000", "techarc", "gone")], columns=["sku", "store", "url"],
    ).to_csv(service.LINKS_FILE, index=False)  # fmt: skip
    scrape("2026-12-28", "techarc", [("u1", 2900, "yes")])
    scrape("2026-12-29", "techarc", [("u1", 2950, "yes")])
    scrape("2026-12-28", "techmatched", [("u2", None, "no")])
    service.load.cache_clear()
    with TestClient(app) as test_client:
        yield test_client
    service.load.cache_clear()


def scrape(day: str, store: str, rows: list[tuple]) -> None:
    folder = service.SCRAPED_DIR / day
    folder.mkdir(parents=True, exist_ok=True)
    table = pd.DataFrame(rows, columns=["url", "price", "in_stock"])
    table.to_csv(folder / f"{store}.csv", index=False)


def test_only_the_six_planned_endpoints_exist(client):
    paths = client.get("/openapi.json").json()["paths"]
    assert {(method, path) for path, methods in paths.items() for method in methods} == ENDPOINTS


def test_every_endpoint_has_an_example(client):
    schema = client.get("/openapi.json").json()
    models = schema["components"]["schemas"]
    for method, path in ENDPOINTS:
        operation = schema["paths"][path][method]
        if method == "post":
            content = operation["requestBody"]["content"]["application/json"]["schema"]
            assert models[content["$ref"].rsplit("/", 1)[-1]]["examples"], path
        elif "{sku}" in path:
            assert operation["parameters"][0]["examples"], path
        else:
            answer = operation["responses"]["200"]["content"]["application/json"]["schema"]
            reference = answer.get("$ref") or answer["items"]["$ref"]
            assert models[reference.rsplit("/", 1)[-1]]["examples"], path


def test_health_and_products(client):
    health = client.get("/health").json()
    assert (health["status"], health["products"]) == ("ok", 4)
    assert (health["sales_data_until"], health["forecast_week_from"]) == (
        "2026-11-30",
        "2026-12-01",
    )
    assert "simulated" in health["note"]
    rows = client.get("/products").json()
    assert [(r["sku"], r["priced"]) for r in rows] == [
        ("01000", True), ("02000", True), ("03000", True), ("08000", False),
    ]  # fmt: skip


def test_forecast(client):
    found = client.post("/forecast", json={"sku": "01000"}).json()
    assert found["expected_units"] == 3.5
    assert (found["week_from"], found["week_to"]) == ("2026-12-01", "2026-12-07")
    assert found["typical_weekly_error"] == 0.5
    assert client.post("/forecast", json={"sku": "02000"}).json()["stock"] is None
    assert client.post("/forecast", json={"sku": "08000"}).status_code == 200  # RAM is forecast


def test_elasticity(client):
    found = client.get("/elasticity/01000").json()
    assert (found["elasticity"], found["low"], found["high"]) == (-4.0, -5.5, -2.5)
    assert "23%" in found["meaning"]  # 0.95 ** -4 = 1.228
    ram = client.get("/elasticity/08000")
    assert ram.status_code == 200
    assert ram.json()["elasticity"] is None
    assert "supply price shock" in ram.json()["meaning"]


def test_optimize_uses_the_default_limits(client):
    """The best price is 1500 x 4 / 3 = 2000, so the 10% change limit stops it at 2700."""
    found = client.post("/optimize", json={"sku": "01000"}).json()
    assert (found["action"], found["new_price"]) == ("CHANGE", 2700)
    assert "maximum_change" in found["active_limits"]
    assert found["limits"] == load_config("optimize")["limits"]


@pytest.mark.parametrize("change", [0.05, 0.12, 0.15])
def test_a_new_limit_changes_the_price_and_is_named(client, change):
    body = {"sku": "01000", "limits": {"maximum_change": change}}
    found = client.post("/optimize", json=body).json()
    assert found["new_price"] == pytest.approx(3000 * (1 - change))
    assert "maximum_change" in found["active_limits"]
    assert found["limits"]["minimum_margin"] == 0.10  # the others keep their defaults
    # The user's limit is for that request only.
    assert client.post("/optimize", json={"sku": "01000"}).json()["new_price"] == 2700


def test_ram_is_hold_with_its_reason_whatever_the_limits(client):
    for limits in ({}, {"maximum_change": 0.3, "minimum_margin": 0}):
        answer = client.post("/optimize", json={"sku": "08000", "limits": limits})
        found = answer.json()
        assert answer.status_code == 200
        assert (found["action"], found["hold_reason"]) == ("HOLD", "excluded")
        assert found["new_price"] == found["current_price"]
        assert "supply price shock" in found["reason"]


@pytest.mark.parametrize("sku", ["99999", "1000", "abc", "' OR 1=1"])
def test_unknown_product_is_404(client, sku):
    answers = [
        client.get(f"/elasticity/{sku}"), client.get(f"/competitors/{sku}"),
        client.post("/forecast", json={"sku": sku}), client.post("/optimize", json={"sku": sku}),
    ]  # fmt: skip
    for answer in answers:
        assert answer.status_code == 404
        assert "No product has the SKU" in answer.json()["detail"]
        assert "GET /products" in answer.json()["detail"]


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({"limits": {"maximum_change": 0.31}}, "maximum_change"),
        ({"limits": {"maximum_change": -0.1}}, "maximum_change"),
        ({"limits": {"minimum_margin": 5}}, "minimum_margin"),
        ({"limits": {"minimum_cover_days": "many"}}, "minimum_cover_days"),
        ({"limits": {"max_change": 0.1}}, "max_change"),  # misspelled
        ({"objective": "sales"}, "objective"),
    ],
)
def test_bad_input_is_422_and_names_the_field(client, body, field):
    answer = client.post("/optimize", json={"sku": "01000", **body})
    assert answer.status_code == 422
    assert field in answer.json()["detail"][0]["loc"]


@pytest.mark.parametrize("raw", ["", "{", '{"limits": {}}', '{"sku": 1000}', "[]"])
def test_broken_bodies_are_422(client, raw):
    for path in ("/optimize", "/forecast"):
        assert client.post(path, content=raw, headers=JSON).status_code == 422


@pytest.mark.parametrize("value", ["NaN", "Infinity", "-Infinity", "1e999"])
def test_not_a_number_is_422(client, value):
    raw = f'{{"sku": "01000", "limits": {{"maximum_competitor_gap": {value}}}}}'
    answer = client.post("/optimize", content=raw, headers=JSON)
    assert answer.status_code == 422
    assert "maximum_competitor_gap" in answer.json()["detail"][0]["loc"]
    for path in ("/optimize", "/forecast"):
        assert client.post(path, content=f'{{"sku": {value}}}', headers=JSON).status_code == 422


def test_limits_are_named_as_the_user_sets_them(client):
    """The best price of 2000 is blocked by unknown stock."""
    found = client.post("/optimize", json={"sku": "02000"}).json()
    assert "minimum_cover_days" in found["active_limits"]
    assert found["simulated_competitor_price"] is None
    body = {"sku": "01000", "limits": {"maximum_competitor_gap": 0.05}}
    found = client.post("/optimize", json=body).json()
    assert (found["new_price"], found["active_limits"]) == (2850, ["maximum_competitor_gap"])
    assert found["simulated_competitor_price"] == 3000


def test_revenue_says_what_happens_to_profit(client):
    """Cost 2,400: 10% cheaper sells 52% more, but earns 300 each instead of 600."""
    found = client.post("/optimize", json={"sku": "03000", "objective": "revenue"}).json()
    assert found["new_price"] == 2700
    assert found["expected_profit_new"] < found["expected_profit_now"]
    assert "revenue should rise by 37%, but profit should fall by 24%" in found["reason"]


@pytest.mark.parametrize(
    "limits", [{"max_change": 0.1}, {"maximum_change": 0.5}, {"minimum_margin": float("nan")}]
)
def test_the_service_refuses_bad_limits_without_the_api(client, limits):
    """The dashboard calls the service directly."""
    with pytest.raises(service.InvalidLimit):
        service.optimize("01000", limits)


def test_competitors_shows_the_latest_day_of_each_store(client):
    found = client.get("/competitors/01000").json()
    assert (found["simulated_price"], found["simulated_price_date"]) == (3000, "2026-11-30")
    rows = {row["store"]: row for row in found["scraped_prices"]}
    assert set(rows) == {"techarc", "techmatched"}  # junaidtech was never scraped here
    assert (rows["techarc"]["price"], rows["techarc"]["scraped_on"]) == (2950, "2026-12-29")
    # No price and out of stock.
    assert (rows["techmatched"]["price"], rows["techmatched"]["in_stock"]) == (None, False)
    gone = client.get("/competitors/02000").json()["scraped_prices"][0]
    assert (gone["listed"], gone["price"]) == (False, None)
    assert client.get("/competitors/08000").json()["scraped_prices"] == []


def test_outputs_are_read_once(client, monkeypatch):
    def fail(*_, **__):
        raise AssertionError("read again")

    monkeypatch.setattr(pd, "read_parquet", fail)
    assert client.post("/optimize", json={"sku": "01000"}).status_code == 200


def test_missing_outputs_stop_the_start_and_say_what_to_run(client, tmp_path):
    service.INPUTS_FILE.unlink()
    service.load.cache_clear()
    with pytest.raises(service.NotReady, match="pricing.cli optimize"), TestClient(app):
        pass


def test_product_links_match_the_shop():
    """The links are a copy without prices, because the shop's product file is sealed."""
    shop = pd.read_csv(CONFIG_DIR / "shop_products.csv", dtype=str).set_index("sku")
    links = pd.read_csv(CONFIG_DIR / "product_links.csv", dtype=str)
    assert list(links) == ["sku", "store", "url"]
    wanted = {
        (sku, store, row[f"{store}_url"])
        for sku, row in shop.iterrows()
        for store in ("junaidtech", "techarc", "techmatched")
        if isinstance(row[f"{store}_url"], str)
    }
    assert set(links.itertuples(index=False, name=None)) == wanted


@pytest.mark.skipif(not service.INPUTS_FILE.is_file(), reason="no saved outputs here")
def test_real_products_agree_with_the_report():
    """All 60 products answer, and the default prices are those of recommendations.csv."""
    service.load.cache_clear()
    report = pd.read_csv(REPORTS_DIR / "recommendations.csv", dtype={"sku": str}).set_index("sku")
    with TestClient(app) as real:
        skus = [row["sku"] for row in real.get("/products").json()]
        assert sorted(skus) == sorted(report.index)
        for sku in skus:
            found = real.post("/optimize", json={"sku": sku}).json()
            assert found["action"] == report.loc[sku, "action"]
            assert found["new_price"] == pytest.approx(report.loc[sku, "new_price"], abs=0.001)
            assert found["reason"] == report.loc[sku, "reason"]
            for path in ("elasticity", "competitors"):
                assert real.get(f"/{path}/{sku}").status_code == 200
            assert real.post("/forecast", json={"sku": sku}).json()["expected_units"] >= 0
