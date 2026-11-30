# Data sources

The first provider is Lighter. Public market data does not require an API key. Documentation checked for this milestone:

- https://docs.lighter.xyz/developers/integration-guides/market-data
- https://docs.lighter.xyz/api/orders/orderbookdetails
- https://docs.lighter.xyz/api/candlesticks/candles
- https://docs.lighter.xyz/api/websocket
- https://docs.lighter.xyz/developers/reference/rate-limits

Base URLs for Lighter mainnet:

| Use | URL |
| --- | --- |
| REST | `https://mainnet.zklighter.elliot.ai` |
| WebSocket | `wss://mainnet.zklighter.elliot.ai/stream` |

A restricted region can open the same socket with `?readonly=true`. If the plain socket returns code `20558` ("restricted jurisdiction"), the hub switches to that documented read-only URL and keeps using it. Set `LIGHTER_WS_URL` to choose the socket explicitly. This service does not send an auth token.

## Discovery

`GET /api/v1/orderBookDetails?filter=all`

The response has `order_book_details` (perps) and `spot_order_book_details` (spot). Binary options are not in this payload. Books without a symbol, market id, price decimals, size decimals, or minimum size are skipped. `market_config.hidden` marks a book as hidden. The console requests active, non-hidden instruments.

The initial selection is the active instrument with the highest `daily_quote_token_volume`. Nothing in the code names a particular market.

## Historical candles

`GET /api/v1/candles`

| Query | Value we send |
| --- | --- |
| `market_id` | Discovered market id |
| `resolution` | `1m`, `5m`, `15m`, `30m`, `1h`, `4h`, `12h`, `1d` |
| `start_timestamp`, `end_timestamp` | Unix milliseconds |
| `count_back` | Requested bar count |
| `set_timestamp_to_end` | `false` so `t` is the candle open |
| `merge_mark_price` | `false` so history matches the trade-candle stream |

The call returns at most 500 candles. Zero-valued fields may be omitted; missing volume is treated as zero, and a candle missing a price is dropped. Abbreviated fields used: `t`, `o`, `h`, `l`, `c`, `v` (base volume), `V` (quote volume), `i` (last trade id). Unadjusted `O`, `H`, `L`, and `C` are ignored.

## Live candles

Subscribe:

```json
{"type": "subscribe", "channel": "candle/{market_id}/{resolution}"}
```

Responses use a colon channel, for example `candle:0:1m`, with `type` `subscribed/candle` or `update/candle`. `candles` holds one bar, or two on a rollover, with `candles[0]` the older bar. Unsubscribe uses the same channel string and `"type": "unsubscribe"`, matching the documented order-book control message.

The service sends WebSocket ping frames every 50 seconds. The docs require some frame at least every 2 minutes. Ping frames do not count toward the client message limit; a JSON `{"type":"ping"}` would.

## Channels identified and not subscribed

These public channels are documented and are not used by this milestone:

| Subscribe channel | Purpose |
| --- | --- |
| `order_book/{market_id}` | Snapshot, then level deltas. Continuity is `begin_nonce` against the previous `nonce`. |
| `trade/{market_id}` | Trade updates |
| `market_stats/all` | Mark, index, funding, and 24h stats |

The chart uses the candle channel, which already carries the latest trade price and volume.

## Rate limits and connections

On Lighter mainnet, an unauthenticated client is held to the standard-account limits:

- REST: 60 requests per rolling minute. `GET /stream` has weight 90 and counts against that budget when the socket is opened.
- WebSocket per IP: 50 connections, 1000 subscriptions per connection, 1000 subscriptions per IP, 200 client messages per minute, 50 in-flight messages.
- Exceeding a limit returns HTTP 429 or 405, and can close the socket. A firewall block cools down for 60 seconds.

This process keeps one upstream socket. Instrument metadata is cached for 60 seconds. Candle history is requested when the selection changes or the stream reconnects.

## Our browser API

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/health` | Process and upstream socket status |
| GET | `/api/exchanges` | Providers and their resolutions |
| GET | `/api/instruments` | Discovered instruments |
| GET | `/api/candles` | Normalized candle history |
| WS | `/ws` | `subscribe` / `unsubscribe`, then `status`, `candle`, and `error` messages |

`daily_price_change` is a Lighter double without a documented unit. Samples on active markets match percentage points, and the console prints it as a 24h percent.
