"""HTTP and WebSocket routes for the market console."""

import json

from fastapi import APIRouter, Query, Request, WebSocket, WebSocketDisconnect

from app.core.errors import AppError
from app.domain.models import Candle, ExchangeInfo, Instrument
from app.domain.resolutions import RESOLUTIONS
from app.market_data.protocol import InvalidClientMessage, SubscribeCommand, parse_client_message

router = APIRouter()
EXCHANGE_ID = "lighter"


@router.get("/health")
async def health(request: Request) -> dict[str, object]:
    hub = request.app.state.hub
    catalog = request.app.state.catalog
    state = hub.state
    return {
        "status": "ok" if state == "connected" else "degraded",
        "exchange": {
            "id": EXCHANGE_ID,
            "stream": state,
            "detail": hub.last_error,
            "subscriptions": hub.subscription_count,
            "confirmed_subscriptions": hub.confirmed_subscription_count,
            "instruments_loaded": catalog.loaded,
        },
    }


@router.get("/api/exchanges", response_model=list[ExchangeInfo])
async def list_exchanges(request: Request) -> list[ExchangeInfo]:
    provider = request.app.state.provider
    return [
        ExchangeInfo(
            id=provider.exchange_id,
            name=provider.display_name,
            resolutions=list(provider.resolutions),
        )
    ]


@router.get("/api/instruments", response_model=list[Instrument])
async def list_instruments(
    request: Request,
    exchange: str = Query(default=EXCHANGE_ID),
    status: str | None = Query(default=None),
    include_hidden: bool = Query(default=False),
) -> list[Instrument]:
    _require_exchange(exchange)
    instruments: list[Instrument] = await request.app.state.catalog.list_instruments(
        exchange=exchange,
        status=status or None,
        include_hidden=include_hidden,
    )
    return instruments


@router.get("/api/instruments/{market_id}", response_model=Instrument)
async def get_instrument(
    market_id: int,
    request: Request,
    exchange: str = Query(default=EXCHANGE_ID),
) -> Instrument:
    _require_exchange(exchange)
    instrument: Instrument | None = await request.app.state.catalog.get(exchange, market_id)
    if instrument is None:
        raise AppError(f"No instrument with market id {market_id}", status_code=404)
    return instrument


@router.get("/api/candles", response_model=list[Candle])
async def get_candles(
    request: Request,
    market_id: int = Query(ge=0),
    resolution: str = Query(),
    limit: int | None = Query(default=None, ge=1, le=500),
    exchange: str = Query(default=EXCHANGE_ID),
) -> list[Candle]:
    _require_exchange(exchange)
    if resolution not in RESOLUTIONS:
        raise AppError(f"Unsupported resolution '{resolution}'", status_code=422)
    settings = request.app.state.settings
    resolved_limit = limit if limit is not None else settings.candle_default_limit
    resolved_limit = min(resolved_limit, settings.candle_max_limit)
    candles: list[Candle] = await request.app.state.history.get_candles(
        exchange,
        market_id,
        resolution,
        resolved_limit,
    )
    return candles


@router.websocket("/ws")
async def market_stream(websocket: WebSocket) -> None:
    await websocket.accept()
    hub = websocket.app.state.hub
    await hub.attach(websocket)
    try:
        while True:
            raw = await websocket.receive_text()
            try:
                command = parse_client_message(raw)
            except InvalidClientMessage as exc:
                await websocket.send_text(_error_text(exc.message))
                continue
            if isinstance(command, SubscribeCommand):
                try:
                    known = await websocket.app.state.catalog.get(
                        command.exchange,
                        command.market_id,
                    )
                except AppError as exc:
                    await websocket.send_text(_error_text(exc.message))
                    continue
                if known is None:
                    await websocket.send_text(
                        _error_text(f"No instrument with market id {command.market_id}")
                    )
                    continue
                await hub.subscribe(
                    websocket,
                    command.exchange,
                    command.market_id,
                    command.resolution,
                )
            else:
                await hub.unsubscribe(websocket)
    except WebSocketDisconnect:
        await hub.detach(websocket)


def _require_exchange(exchange: str) -> None:
    if exchange != EXCHANGE_ID:
        raise AppError(f"Unknown exchange '{exchange}'", status_code=404)


def _error_text(message: str) -> str:
    return json.dumps({"type": "error", "message": message})
