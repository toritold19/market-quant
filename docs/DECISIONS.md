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

## Candle requests sit on timeframe boundaries

Lighter documents `start_timestamp` as inclusive and caps a response at 500 candles. `count_back` is a hint when the start is 0; an explicit range takes precedence and is not a strict length. The end bound is not documented as inclusive or exclusive. The requested window therefore starts on the open of the oldest bucket and ends on the next boundary after the bucket that contains "now", which keeps the in-progress candle inside the range. Candles outside that window are dropped. Missing opens are not invented.

## A subscription is confirmed by `subscribed/candle`

Writing a subscribe frame does not make the channel active. The exchange acknowledgement does. An update before that acknowledgement is ignored. An error that names the channel, or an error while one subscribe is the only unacked request, removes it. With several unacked subscribes and no channel on the error, none of them is marked confirmed and none is guessed.

## One queue per browser

Fan-out used to await each browser send before moving to the next client. A stalled send now blocks only that client's task. The queue holds 32 messages and drops the oldest when it is full, so a stuck tab cannot grow memory without a bound.

## Last trade and candle close stay separate

The headline can show a last-trade price, the latest candle close, or the discovery snapshot. They are different fields. The trade channel is not subscribed, so the live last-trade field is empty and the candle close is what moves. The snapshot from `orderBookDetails` is only the value shown before the first candle.

## Quote volume is grouped by quote asset

`daily_quote_token_volume` is denominated in `quote_asset_id`. There is no verified USD volume on this payload, so the initial selection never sorts those numbers across quote assets.

## Order book continuity uses nonce, not offset

Lighter's order book channel sends a snapshot on `subscribed/order_book`, then changed levels on `update/order_book`. A level's size is the new total, and zero removes it. `begin_nonce` must equal the previous `nonce`. `offset` belongs to the API server and is not continuous, so it is not a sequence check. When the chain breaks, the book is invalidated and the hub unsubscribes and subscribes again. The next snapshot is the first live book.

## The browser receives book state, not deltas

Candle fan-out can drop the oldest queued message. An order book cannot. The hub stores one latest book per browser socket. That message is a full state with a status. Levels are included only when the status is `live`, so a client that falls behind cannot keep an invalid book on screen.

## No trading surface

There is no order endpoint, signer, key, or wallet client. The dependency set is the read path only.
