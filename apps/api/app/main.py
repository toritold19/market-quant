"""Application entrypoint."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api.routes import router
from app.core.config import Settings
from app.core.errors import AppError
from app.core.logging import configure_logging
from app.instruments.service import InstrumentCatalog
from app.market_data.history import CandleHistory
from app.market_data.hub import LiveMarketHub
from app.market_data.session_cache import SessionCandleCache
from app.providers.lighter.rest import LighterProvider, LighterRestClient


def create_app(settings: Settings | None = None) -> FastAPI:
    resolved = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        configure_logging(resolved.log_level)
        rest = LighterRestClient(resolved.lighter_rest_base_url)
        provider = LighterProvider(rest)
        catalog = InstrumentCatalog(provider, resolved.instrument_cache_seconds)
        app.state.settings = resolved
        app.state.provider = provider
        app.state.catalog = catalog
        app.state.history = CandleHistory(provider, catalog)
        app.state.session_candles = SessionCandleCache()
        app.state.hub = LiveMarketHub(resolved)
        await app.state.hub.start()
        try:
            yield
        finally:
            await app.state.hub.stop()
            await rest.aclose()

    app = FastAPI(title="Market Intelligence", version="0.1.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=resolved.cors_origin_list,
        allow_methods=["GET", "OPTIONS"],
        allow_headers=["*"],
    )

    @app.exception_handler(AppError)
    async def handle_app_error(_request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.message})

    app.include_router(router)
    if resolved.web_dist_dir:
        dist = Path(resolved.web_dist_dir)
        if dist.is_dir():
            app.mount("/", StaticFiles(directory=dist, html=True), name="web")
    return app


app = create_app()
