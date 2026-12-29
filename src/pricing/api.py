"""HTTP API over the saved outputs: `uv run uvicorn pricing.api:app`. All logic is in `service`."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import date
from typing import Annotated, Any, Literal

from fastapi import FastAPI, Path, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from pricing import service

MOUSE_PAD = "01350"  # used in the examples


def example(value: dict[str, Any], **settings: Any) -> ConfigDict:
    """Settings that show `value` as the example on the /docs page."""
    return ConfigDict(json_schema_extra={"examples": [value]}, **settings)


def limit(name: str, meaning: str) -> Any:
    low, high = service.LIMIT_RANGES[name]
    return Field(default=None, ge=low, le=high, allow_inf_nan=False, description=meaning)


class Problem(BaseModel):
    detail: str


class Health(BaseModel):
    model_config = example(
        {"status": "ok", "products": 60, "sales_data_until": "2026-11-30",
         "forecast_week_from": "2026-12-01", "trained_until_week": "2026-09-22",
         "note": service.SIMULATED}
    )  # fmt: skip
    status: str
    products: int
    sales_data_until: date
    forecast_week_from: date
    trained_until_week: date
    note: str


class Product(BaseModel):
    model_config = example(
        {"sku": MOUSE_PAD, "name": "Steelseries QcK Cloth Mousepad", "category": "mouse_pads",
         "price": 2680, "priced": True}
    )  # fmt: skip
    sku: str
    name: str
    category: str
    price: float | None
    priced: bool = Field(description="False for RAM, which is forecast but always HOLD")


class ForecastRequest(BaseModel):
    model_config = example({"sku": MOUSE_PAD}, extra="forbid")
    sku: str


class Forecast(BaseModel):
    sku: str
    name: str
    week_from: date
    week_to: date
    price: float | None
    expected_units: float | None = Field(
        description="Demand in the whole week at this price, even if stock is lower"
    )
    open_days: int
    stock: float | None = Field(description="Empty when the stock count is not reliable")
    typical_weekly_error: float = Field(
        description="Error over all products in the final test weeks (WAPE): 0.55 means 55%"
    )


class Elasticity(BaseModel):
    model_config = example(
        {"sku": MOUSE_PAD, "name": "Steelseries QcK Cloth Mousepad", "category": "mouse_pads",
         "elasticity": -2.95, "low": -3.83, "high": -2.07,
         "meaning": "A 5% lower price should raise demand by about 16%."}
    )  # fmt: skip
    sku: str
    name: str
    category: str
    elasticity: float | None = Field(description="Empty for RAM")
    low: float | None = Field(description="Lower end of the 95% interval")
    high: float | None = Field(description="Upper end of the 95% interval")
    meaning: str


class Limits(BaseModel):
    """Leave a limit out to use the shop's default."""

    model_config = ConfigDict(extra="forbid")  # a misspelled limit must not be ignored
    minimum_margin: float | None = limit("minimum_margin", "(price - cost) / price")
    maximum_change: float | None = limit("maximum_change", "Per update, up or down")
    maximum_competitor_gap: float | None = limit(
        "maximum_competitor_gap", "From the median simulated competitor, up or down"
    )
    minimum_cover_days: float | None = limit(
        "minimum_cover_days", "No price cut with less stock than this"
    )


class OptimizeRequest(BaseModel):
    model_config = example({"sku": MOUSE_PAD, "limits": {"maximum_change": 0.05}}, extra="forbid")
    sku: str
    limits: Limits = Limits()
    objective: Literal["profit", "revenue"] | None = None


class Recommendation(BaseModel):
    sku: str
    name: str
    week_from: date
    action: Literal["CHANGE", "HOLD"]
    current_price: float | None
    simulated_competitor_price: float | None = Field(
        description="Median used by the competitor limit. Real prices are in /competitors"
    )
    new_price: float | None
    price_change: float | None
    demand_change: float | None
    expected_gain: float | None = Field(description="Share of the profit or revenue today")
    expected_units_now: float | None = Field(description="Demand, even if stock is lower")
    expected_profit_now: float | None = Field(
        description="PKR, if stock is enough. Trust the percentages more"
    )
    expected_profit_new: float | None
    reason: str
    hold_reason: str | None
    active_limits: list[str] = Field(description="Limits that blocked a better price")
    broken_now: list[str] = Field(description="Limits the current price is already outside")
    objective: str
    limits: dict[str, float]


class ScrapedPrice(BaseModel):
    store: str
    scraped_on: date
    listed: bool = Field(description="False if the store no longer shows this product")
    price: float | None
    in_stock: bool | None
    url: str


class Competitors(BaseModel):
    sku: str
    name: str
    simulated_price: float | None
    simulated_price_date: date
    scraped_prices: list[ScrapedPrice]
    note: str


@asynccontextmanager
async def load_once(_: FastAPI) -> AsyncIterator[None]:
    service.load()  # a missing file stops the start with a clear message
    yield


app = FastAPI(
    title="Dynamic pricing",
    description=f"Demand forecast and price recommendation. {service.SIMULATED}",
    lifespan=load_once,
)
NOT_FOUND: dict[int | str, dict[str, Any]] = {404: {"model": Problem, "description": "Unknown SKU"}}
Sku = Annotated[
    str,
    Path(
        description="5 digits, see GET /products",
        openapi_examples={"mouse pad": {"value": MOUSE_PAD}},
    ),
]


@app.exception_handler(service.UnknownProduct)
def unknown_product(_: Request, error: service.UnknownProduct) -> JSONResponse:
    return JSONResponse({"detail": str(error)}, status_code=404)


@app.exception_handler(RequestValidationError)
def invalid_input(_: Request, error: RequestValidationError) -> JSONResponse:
    """The usual 422 without the input itself: NaN cannot be written back as JSON."""
    kept = [{name: row[name] for name in ("type", "loc", "msg")} for row in error.errors()]
    return JSONResponse({"detail": kept}, status_code=422)


@app.get("/health")
def health() -> Health:
    """Is the API ready, and which week does it forecast?"""
    return Health(**service.status())


@app.get("/products")
def products() -> list[Product]:
    """All products with their current simulated price."""
    return [Product(**row) for row in service.products()]


@app.post("/forecast", responses=NOT_FOUND)
def forecast(request: ForecastRequest) -> Forecast:
    """Expected units in the next 7 days at the current price. Works for RAM too."""
    return Forecast(**service.forecast(request.sku))


@app.get("/elasticity/{sku}", responses=NOT_FOUND)
def elasticity(sku: Sku) -> Elasticity:
    """How strongly demand reacts to price, with its 95% interval."""
    return Elasticity(**service.elasticity(sku))


@app.post("/optimize", responses=NOT_FOUND)
def optimize(request: OptimizeRequest) -> Recommendation:
    """Recommended price inside the limits, or HOLD with the reason. RAM is always HOLD."""
    limits = request.limits.model_dump(exclude_none=True)
    return Recommendation(**service.optimize(request.sku, limits, request.objective))


@app.get("/competitors/{sku}", responses=NOT_FOUND)
def competitors(sku: Sku) -> Competitors:
    """Latest real prices in other stores, with the day they were scraped."""
    return Competitors(**service.competitors(sku))
