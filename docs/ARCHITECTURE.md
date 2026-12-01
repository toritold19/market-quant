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

- `app/domain` holds the normalized instrument, candle, and order book models. Prices and quantities are `Decimal` values and are serialized as strings.
- `app/providers/lighter` is the only code that knows Lighter URLs, field names, and channel names.
- `app/instruments` caches discovery and filters it. The active instrument is chosen in the browser from that list.
- `app/market_data` loads candle history and fans one Lighter stream out to browser sockets. The order book engine for each selected market lives here, beside the candle hub.
- `apps/web` renders the console. Lightweight Charts is the only chart implementation, and it never sees a Lighter payload.

A future exchange is a new provider plus a registry entry. The history service, the browser protocol, and the chart stay as they are.

## Active instrument

The API can serve any discovered market. Instruments are keyed by exchange and market id, so a market id from another provider cannot collide with a Lighter id. Each browser socket subscribes to one market and one resolution. The console keeps a single selection. The upstream socket subscribes only to channels that still have listeners and resubscribes after a disconnect.

An upstream candle channel is confirmed only after Lighter sends `subscribed/candle`. `update/candle` does not confirm a subscription. The order book channel is confirmed only after `subscribed/order_book`. `update/order_book` does not confirm it. The browser `subscribed` message is the candle acknowledgement. The order book is a separate `order_book` message. A failed subscription is removed from the confirmed set.

## Time and precision

Candle open times are Unix milliseconds on the wire and UTC `datetime` values internally. The chart receives Unix seconds because that is what Lightweight Charts v5 uses for UTC timestamps. Axis labels and the last-candle clock are formatted in UTC.

JSON numbers from Lighter are parsed with `parse_float=Decimal`, so a value such as `0.3` stays `0.3`. The chart then converts those strings with `Number` because the canvas series API requires JavaScript numbers. The price readout continues to use the decimal string and the instrument's `price_decimals`.

## Prices

`last_trade_price` is a trade price. Candle `close` is not one, and the candle stream never copies `close` into `last_trade_price`. The headline prefers a live last-trade price. This service does not subscribe to the trade channel, so that value stays unset. The latest candle close is the fallback. The discovery snapshot is used only before either live value exists, and the label says which source is on screen.

## Live updates

Historical candles are loaded with `setData`. A live candle calls `series.update`, which replaces the bar when the open time matches the last bar and appends it when the open time is newer. Older bars are ignored. A rollover message can contain the closed bar and the new bar; they are applied oldest first. A candle that arrives while history is loading is kept and applied after `setData`, including when it updates the current bar. A response for an older instrument or timeframe is discarded.

After the browser socket reconnects, or the upstream feed moves from `reconnecting` to `connected`, the console reloads history and replaces the series so a gap is filled without duplicating bars. Messages for the previous selection are ignored.

Each browser socket has its own send queue, capped at 32 messages, for candles and status. A full queue drops the oldest of those messages. Order book updates replace a single latest-state slot instead, because dropping a delta would leave the browser on a book that is no longer valid. One slow browser cannot delay the others. Disconnect cancels that socket's sender.

The order book is live only after a snapshot, and only while each update's `begin_nonce` matches the previous `nonce`. A gap, a duplicate, or an out-of-order update clears the book and asks Lighter for a new snapshot. The browser is not told that book is live in between.
