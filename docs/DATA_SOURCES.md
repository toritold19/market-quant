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

The initial selection compares `daily_quote_token_volume` only inside one quote asset. The denominator is `quote_asset_id` on that exchange. `orderBookDetails` has no verified USD volume, so a volume in one quote asset is never ranked against a volume in another. The largest quote group is used. Equal-sized groups break the tie by quote asset id, then by symbol and market id inside the group. An instrument with no `quote_asset_id` is not volume-ranked. Nothing in the code names a particular market.

## Historical candles

`GET /api/v1/candles`

| Query | Value we send |
| --- | --- |
| `market_id` | Discovered market id |
| `resolution` | `1m`, `5m`, `15m`, `30m`, `1h`, `4h`, `12h`, `1d` |
| `start_timestamp`, `end_timestamp` | Unix milliseconds, aligned to the resolution |
| `count_back` | Requested bar count. With an explicit range this is a hint, not a strict length |
| `set_timestamp_to_end` | `false` so `t` is the candle open |
| `merge_mark_price` | `false` so history matches the trade-candle stream |

`start_timestamp` is the open of the oldest of the requested buckets and is inclusive. `end_timestamp` is the next resolution boundary after the bucket that contains the request time, so the in-progress candle is inside the range and the following candle is not. Both values sit on a timeframe boundary. Lighter does not document the end bound as inclusive or exclusive; candles with `t` at or after the requested end are dropped locally.

The call returns at most 500 candles and may return fewer. A short array is partial history: missing opens are not synthesized. Duplicate opens keep the candle with the greater last trade id. Zero-valued fields may be omitted; missing volume is treated as zero, and a candle missing a price is dropped. Abbreviated fields used: `t`, `o`, `h`, `l`, `c`, `v` (base volume), `V` (quote volume), `i` (last trade id). Unadjusted `O`, `H`, `L`, and `C` are ignored. Candle `c` stays the candle close. It is not stored as `last_trade_price`.

## Live candles

Subscribe:

```json
{"type": "subscribe", "channel": "candle/{market_id}/{resolution}"}
```

Responses use a colon channel, for example `candle:0:1m`, with `type` `subscribed/candle` or `update/candle`. `subscribed/candle` is the acknowledgement. `update/candle` is not. `candles` holds one bar, or two on a rollover, with `candles[0]` the older bar. An acknowledgement with no usable candles still confirms the channel.

The hub keeps four states for each channel on the current connection: desired (a browser still wants it), sent (the subscribe frame was written), confirmed (the acknowledgement arrived), and pending unsubscribe (the unsubscribe frame was written). The docs do not define an unsubscribe acknowledgement, so a channel is not confirmed after that write. Disconnect clears sent, confirmed, pending, and failed state. The next connection subscribes again and waits for a new acknowledgement.

An error that includes a candle channel, in either `candle:1:1m` or `candle/1/1m` form, fails that channel. An error that names `order_book` or `trade`, with a colon or a slash, fails that channel. An error with no channel fails a subscription only when exactly one subscribe across the candle, book, and trade channels is still unacknowledged. A failed channel is not confirmed. It is not retried on that connection until the browser subscribes to it again.

Unsubscribe uses the same channel string and `"type": "unsubscribe"`, matching the documented order-book control message.

The service sends WebSocket ping frames every 50 seconds. The docs require some frame at least every 2 minutes. Ping frames do not count toward the client message limit; a JSON `{"type":"ping"}` would.

## Live order book

Subscribe:

```json
{"type": "subscribe", "channel": "order_book/{market_id}"}
```

`subscribed/order_book` is the acknowledgement and a full snapshot. `update/order_book` is not an acknowledgement. Response channels use a colon, for example `order_book:0`. Each message carries an `order_book` object with `bids` and `asks`. A level is `{price, size}`, both decimal strings. `size` is the new total at that price. A size of zero removes the level. An update lists only the levels that changed; an empty side means that side did not change.

Continuity uses `nonce`. An update is applied only when its `begin_nonce` equals the previous message's `nonce` and the new `nonce` is greater. `offset` is not a sequence and is ignored. A duplicate nonce, a gap, a missing nonce, an out-of-order update, or a snapshot that cannot be parsed invalidates the book. Recovery is the documented one: unsubscribe, subscribe, and wait for a new `subscribed/order_book`. The book is not published as live until that snapshot applies.

The service sends the browser a full order book state (`type: "order_book"`), not Lighter deltas. Levels are included only while the state is `live`.

## Live trades

Subscribe:

```json
{"type": "subscribe", "channel": "trade/{market_id}"}
```

The documented envelope uses `subscribed/<channel>` as the acknowledgement. The published trade example is `type: "update/trade"` with a `trades` array. This service accepts both `subscribed/trade` and `update/trade`. Because prints are additive, the first well-formed `update/trade` after the subscribe frame was written also confirms the channel. A frame whose `trades` field is not a list does not confirm it and does not invalidate the feed. Response channels use a colon, for example `trade:0`.

Fields taken from the trade object when they are present and valid:

| Field | Use |
| --- | --- |
| `trade_id_str`, else `trade_id` | Print identity. A missing id drops the print |
| `timestamp` | Unix milliseconds, as the schema comment labels it. A seconds-sized value is dropped, not scaled |
| `size` | Base quantity. Must be finite and greater than zero |
| `price` | Must be finite and greater than zero |
| `usd_amount` | Stored as USD notional only when it parses as a finite amount of zero or more. Price times size is not a substitute |
| `is_maker_ask` | Boolean only. `false` is an aggressive buy and the taker id is `bid_id`. `true` is an aggressive sell and the taker id is `ask_id`. Any other value, including the string `"true"`, leaves the side unknown |
| `market_id` | When present, must match the channel. A mismatch drops the print |
| `market_symbol` | Instrument label when it is a non-empty string |
| `type` | Kept as the print type when it is a string (`trade`, `liquidation`, `deleverage`, `market-settlement` in the docs) |

`liquidation_trades` on the same envelope is parsed with the same rules. A trade id that appears in both arrays is kept once. The envelope `nonce` is not used as a sequence. The docs do not say it is continuous the way `begin_nonce` is for the book.

`docs.lighter.xyz` names `is_maker_ask` and does not define it in prose. The mapping above is `false` = aggressive buy and `true` = aggressive sell. It is not inferred from the print's price.

`GET /api/preferences` returns the preferred initial exchange and symbol. `GET /api/sessions` returns analytical session levels for one instrument from 15-minute candles. Those candle reads are reused for a short time by an in-process cache keyed by exchange, market id, and resolution. The trade tape is not treated as complete, so VWAP on that route is a candle approximation. The reference calendar is unverified. Tokyo is 09:00–18:00 `Asia/Tokyo`. Daily levels are UTC calendar days.

The service sends the browser a market-flow snapshot (`type: "market_flow"`). Volume, the large-trade lookback, the liquidity label, delta, sweeps, and absorption all use the selected candle period (`1m`, `5m`, `15m`, `30m`, `1h`, `4h`, `12h`, or `1d`), one period at a time. A USD total is included only when every print in that period had `usd_amount`. Liquidity numbers come only from a book whose status is `live`.

## Channels identified and not subscribed

This public channel is documented and is not used:

| Subscribe channel | Purpose |
| --- | --- |
| `market_stats/all` | Mark, index, funding, and 24h stats |

The chart uses the candle channel. Its close updates as trades occur, and this service keeps that value as candle close rather than a last-trade print. Volume on the histogram is base size (`v`). Executed volume on the market-flow panel is the trade `size` sum, not the candle histogram.

## Rate limits and connections

On Lighter mainnet, an unauthenticated client is held to the standard-account limits:

- REST: 60 requests per rolling minute. `GET /stream` has weight 90 and counts against that budget when the socket is opened.
- WebSocket per IP: 50 connections, 1000 subscriptions per connection, 1000 subscriptions per IP, 200 client messages per minute, 50 in-flight messages.
- Exceeding a limit returns HTTP 429 or 405, and can close the socket. A firewall block cools down for 60 seconds.

This process keeps one upstream socket. Instrument metadata is cached for 60 seconds. Candle history is requested when the selection changes or the stream reconnects.

## Our browser API

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/health` | Process and upstream socket status. `subscriptions` counts channels with browser listeners. `confirmed_subscriptions` counts channels Lighter has acknowledged on this connection |
| GET | `/api/exchanges` | Providers and their resolutions |
| GET | `/api/instruments` | Discovered instruments. Lookup is `(exchange, market_id)` |
| GET | `/api/candles` | Normalized candle history |
| WS | `/ws` | `subscribe` / `unsubscribe`, then `status`, `subscribed`, `candle`, `order_book`, `market_flow`, and `error` messages |

`subscribed` is sent to the browser only after the upstream `subscribed/candle` acknowledgement. A candle for a channel that is not confirmed is not forwarded. `order_book` is a separate message. It is not a candle. Its `status` is `syncing`, `live`, `invalid`, `resyncing`, or `disconnected`, and levels are omitted unless the status is `live`. `market_flow` is a separate message. It carries executed volume, large trades, resting liquidity, sweeps, absorption, and delta. Each of those has its own status: `live`, `stale`, `unavailable`, `initializing`, or `invalid`.

Each browser socket has its own sender and a queue of 32 messages for candles, status, and errors. A full queue drops the oldest of those messages. Order book state and market flow are not placed on that queue. The socket keeps only the latest full book and the latest flow, so a slow client cannot drop an invalidation or keep showing an older book as live.

`daily_price_change` is a Lighter double without a documented unit. Samples on active markets match percentage points, and the console prints it as a 24h percent.
