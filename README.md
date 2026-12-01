# Market Intelligence

Read-only market console. The API discovers instruments from Lighter, serves normalized candles, and forwards the public candle stream, the selected instrument's order book, and a market-flow reading from executed trades. The browser charts candles with TradingView Lightweight Charts and never calls the exchange itself.

The first screen lets you pick the exchange, one instrument, and a timeframe. The preferred initial instrument is Lighter's XAU market when discovery lists that symbol. If it does not, the default is the most active market inside the quote asset shared by the largest group of markets. Quote volumes denominated in different assets are not compared. A market id is not hardcoded into that choice.

## Run locally

Requires Python 3.12+ and Node.js 22+.

```bash
python3 -m venv apps/api/.venv
apps/api/.venv/bin/pip install -e "apps/api[dev]"
apps/api/.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8741
```

In a second shell:

```bash
npm --prefix apps/web install
npm --prefix apps/web run dev
```

Open http://localhost:8742. The dev server proxies `/api`, `/health`, and `/ws` to the API on port 8741.

Optional settings are listed in `.env.example`. Public market data needs no API key. From a restricted region, set `LIGHTER_WS_URL` to `wss://mainnet.zklighter.elliot.ai/stream?readonly=true`.

## Docker Compose

```bash
docker compose -f infra/docker-compose.yml up --build
```

The web service is published on port 8742 and the API on port 8741.

## Tests

```bash
make test
make lint
```

The test suite uses recorded payloads. It does not open a connection to Lighter.

## Docs

- [Architecture](docs/ARCHITECTURE.md)
- [Data sources](docs/DATA_SOURCES.md)
- [Decisions](docs/DECISIONS.md)
- [Roadmap](docs/ROADMAP.md)

Charts include the TradingView Lightweight Charts attribution notice and link to https://www.tradingview.com/.
