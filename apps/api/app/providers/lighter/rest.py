"""Lighter public REST client."""

from typing import Any

import httpx

from app.core.decimals import loads_decimal
from app.core.errors import AppError
from app.domain.models import Candle, Instrument
from app.domain.resolutions import RESOLUTIONS
from app.providers.lighter.normalize import candle_from_wire, normalize_order_book_details


class LighterRestClient:
    def __init__(self, base_url: str, client: httpx.AsyncClient | None = None) -> None:
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(
            base_url=base_url.rstrip("/"),
            timeout=httpx.Timeout(15.0, connect=5.0),
            headers={
                "Accept": "application/json",
                "User-Agent": "market-intelligence/0.1",
            },
        )

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def get_json(self, path: str, params: dict[str, str | int]) -> dict[str, Any]:
        try:
            response = await self._client.get(path, params=params)
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            raise AppError(
                f"Lighter returned HTTP {exc.response.status_code} for {path}",
                status_code=502,
            ) from exc
        except httpx.RequestError as exc:
            raise AppError("Lighter market data is unreachable", status_code=503) from exc
        try:
            payload = loads_decimal(response.content)
        except ValueError as exc:
            raise AppError("Lighter returned a response that is not JSON", status_code=502) from exc
        if not isinstance(payload, dict):
            raise AppError("Lighter returned an unexpected payload", status_code=502)
        code = payload.get("code")
        if code not in (None, 200):
            message = payload.get("message") or f"Lighter error code {code}"
            raise AppError(str(message), status_code=502)
        return payload


class LighterProvider:
    exchange_id = "lighter"
    display_name = "Lighter"
    resolutions = RESOLUTIONS

    def __init__(self, rest: LighterRestClient) -> None:
        self._rest = rest

    async def list_instruments(self) -> list[Instrument]:
        payload = await self._rest.get_json("/api/v1/orderBookDetails", {"filter": "all"})
        return normalize_order_book_details(payload, exchange=self.exchange_id)

    async def fetch_candles(
        self,
        market_id: int,
        resolution: str,
        start_ms: int,
        end_ms: int,
        count_back: int,
    ) -> list[Candle]:
        payload = await self._rest.get_json(
            "/api/v1/candles",
            {
                "market_id": market_id,
                "resolution": resolution,
                "start_timestamp": start_ms,
                "end_timestamp": end_ms,
                "count_back": count_back,
                "set_timestamp_to_end": "false",
                "merge_mark_price": "false",
            },
        )
        raw_candles = payload.get("c")
        if not isinstance(raw_candles, list):
            raise AppError(
                "Lighter candles response did not include a candle array",
                status_code=502,
            )
        candles: list[Candle] = []
        for item in raw_candles:
            if not isinstance(item, dict):
                continue
            candle = candle_from_wire(
                item,
                exchange=self.exchange_id,
                market_id=market_id,
                resolution=resolution,
            )
            if candle is not None:
                candles.append(candle)
        return candles
