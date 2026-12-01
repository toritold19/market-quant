# Architecture

Market Intelligence is a read-only console. The browser talks only to this API. Exchange clients live behind a provider boundary, and the chart renders normalized candles rather than exchange messages.

```
Browser  --HTTP/WS-->  FastAPI  --REST/WS-->  Lighter public API
                         |
                         +-- Instrument catalog
                         +-- Candle history
                         +-- Live hub (one upstream socket)
```

## Boundaries

- `app/domain` holds the normalized instrument, candle, order book, trade, and market-flow models, plus instrument profiles and analytical sessions. Prices and quantities are `Decimal` values and are serialized as strings. Parsing of Lighter payloads stays in the provider. Flow metrics read the trade engine and a live book view. Session levels read normalized candles and, when a complete trade tape is supplied, trades. They do not parse exchange messages.
- `app/providers/lighter` is the only code that knows Lighter URLs, field names, and channel names.
- `app/instruments` caches discovery and filters it. The active instrument is chosen in the browser from that list.
- `app/market_data` loads candle history and fans one Lighter stream out to browser sockets. The order book engine and the market-flow state for each selected market live here, beside the candle hub.
- `apps/web` renders the console. Lightweight Charts is the only chart implementation, and it never sees a Lighter payload.

A future exchange is a new provider plus a registry entry. The history service, the browser protocol, and the chart stay as they are.

## Active instrument

The API can serve any discovered market. Instruments are keyed by exchange and market id, so a market id from another provider cannot collide with a Lighter id. Each browser socket subscribes to one market and one resolution. The console keeps a single selection. The upstream socket subscribes only to channels that still have listeners and resubscribes after a disconnect.

`GET /api/preferences` publishes the preferred initial instrument as an exchange id and a symbol. The browser resolves that symbol against the catalog and, if it is missing, falls back to the quote-volume rule. A market id is not part of the preference. `GET /api/sessions` computes levels for that one request. There is no process-wide selected instrument and no process-wide session.

An upstream candle channel is confirmed only after Lighter sends `subscribed/candle`. `update/candle` does not confirm a subscription. The order book channel is confirmed only after `subscribed/order_book`. `update/order_book` does not confirm it. The trade channel is confirmed by `subscribed/trade` or by the first well-formed `update/trade` after the subscribe frame was written. That second path is a choice for this additive channel: the published trade example is `update/trade`, and prints are deduplicated by id. A failed subscription is removed from the confirmed set. The browser `subscribed` message is the candle acknowledgement. The order book and the market flow are separate messages.

## Time and precision

Candle open times are Unix milliseconds on the wire and UTC `datetime` values internally. The chart receives Unix seconds because that is what Lightweight Charts v5 uses for UTC timestamps. Axis labels and the last-candle clock are formatted in UTC.

JSON numbers from Lighter are parsed with `parse_float=Decimal`, so a value such as `0.3` stays `0.3`. The chart then converts those strings with `Number` because the canvas series API requires JavaScript numbers. The price readout continues to use the decimal string and the instrument's `price_decimals`.

## Prices

`last_trade_price` is the price of an executed trade, the print with the greatest timestamp on the trade channel. Candle `close` is not copied into it. The headline uses that trade price while the trade feed is live or stale, then the latest candle close, then the discovery snapshot. The label says which source is on screen. A stale trade price is labeled stale. An invalid or initializing feed hides the trade price. Changing the timeframe does not reset the trade engine. Changing the instrument drops that market's flow when no browser is still listening.

## Live updates

Historical candles are loaded with `setData`. A live candle calls `series.update`, which replaces the bar when the open time matches the last bar and appends it when the open time is newer. Older bars are ignored. A rollover message can contain the closed bar and the new bar; they are applied oldest first. A candle that arrives while history is loading is kept and applied after `setData`, including when it updates the current bar. A response for an older instrument or timeframe is discarded.

After the browser socket reconnects, or the upstream feed moves from `reconnecting` to `connected`, the console reloads history and replaces the series so a gap is filled without duplicating bars. Messages for the previous selection are ignored.

Each browser socket has its own send queue, capped at 32 messages, for candles and status. A full queue drops the oldest of those messages. Order book updates replace a single latest-state slot instead, because dropping a delta would leave the browser on a book that is no longer valid. Market flow uses a second latest-state slot for the same reason: a slow client must not drop an invalidation or queue an unbounded history of readings. One slow browser cannot delay the others. Disconnect cancels that socket's sender.

The order book is live only after a snapshot, and only while each update's `begin_nonce` matches the previous `nonce`. A gap, a duplicate, or an out-of-order update clears the book and asks Lighter for a new snapshot. The browser is not told that book is live in between.
