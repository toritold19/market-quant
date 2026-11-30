# Decisions

## Call the public API directly

The official `lighter-python` SDK is a generated trading client. Its `WsClient` subscribes to `order_book` and `account_all` only, and public market data does not need signing. This service uses `httpx` and `websockets` against the documented REST and WebSocket surfaces so candle subscriptions are not blocked on SDK methods that do not exist.

## One provider boundary

Lighter field names stop in `app/providers/lighter`. The rest of the API and the chart use `Instrument` and `Candle`. Adding an exchange means a new adapter, not a new chart.

## Trade candles, not mark candles

`merge_mark_price` stays false. The live channel is `candle/{market}/{resolution}`, whose open on Lighter mainnet is the first trade of the bar. Mixing mark prices into history would make the REST snapshot disagree with the stream.

## Decimal strings on the API

Financial values stay `Decimal` until the JSON boundary, where they become strings. That preserves values such as `0.00070` and `10.000000`. Lightweight Charts v5 cannot accept those strings, so the series converts them to numbers at the chart boundary only.

## Selection stays in the browser

The server does not store one global active market. Each console chooses one instrument, which matches the milestone, and two browsers can watch different markets through the same upstream socket.

## Read-only socket when the region is blocked

Lighter's plain stream URL can return HTTP 400 with code `20558` from a restricted jurisdiction, while public REST still answers. The docs say that same socket with `?readonly=true` still serves read-only data. The hub makes that switch after the error and does not send an auth token.

## Keepalive uses protocol pings

Lighter closes a client that sends no frame for 2 minutes. WebSocket ping frames satisfy that rule and are excluded from the 200 client messages per minute. JSON ping messages are not sent.

## Volume is base size

The histogram uses `v`, the base-token volume. Quote volume stays on the normalized candle for later use.

## No trading surface

There is no order endpoint, signer, key, or wallet client. The dependency set is the read path only.
