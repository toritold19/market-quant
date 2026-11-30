"""Normalized market data models.

Prices and quantities stay as decimals. JSON responses encode them as strings
so clients do not inherit binary floating-point rounding.
"""

from datetime import UTC, datetime

from pydantic import BaseModel, ConfigDict, Field, field_serializer

from app.core.decimals import DecimalJson


class ExchangeInfo(BaseModel):
    id: str
    name: str
    resolutions: list[str]


class Instrument(BaseModel):
    model_config = ConfigDict(extra="ignore")

    exchange: str
    symbol: str
    market_id: int
    kind: str
    status: str
    base_asset_id: int | None = None
    quote_asset_id: int | None = None
    price_decimals: int = Field(ge=0)
    size_decimals: int = Field(ge=0)
    min_base_amount: DecimalJson
    min_quote_amount: DecimalJson
    last_trade_price: DecimalJson | None = None
    daily_quote_volume: DecimalJson | None = None
    daily_base_volume: DecimalJson | None = None
    daily_price_change: DecimalJson | None = None
    hidden: bool = False


class Candle(BaseModel):
    model_config = ConfigDict(extra="ignore")

    exchange: str
    market_id: int
    resolution: str
    open_time: datetime
    open_time_ms: int
    open: DecimalJson
    high: DecimalJson
    low: DecimalJson
    close: DecimalJson
    base_volume: DecimalJson
    quote_volume: DecimalJson
    last_trade_id: int | None = None

    @field_serializer("open_time")
    def serialize_open_time(self, value: datetime) -> str:
        return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
