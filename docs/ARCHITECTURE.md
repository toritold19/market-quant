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

- `app/domain` holds the normalized instrument and candle models. Prices and quantities are `Decimal` values and are serialized as strings.
- `app/providers/lighter` is the only code that knows Lighter URLs, field names, and channel names.
- `app/instruments` caches discovery and filters it. The active instrument is chosen in the browser from that list.
- `app/market_data` loads candle history and fans one Lighter stream out to browser sockets.
- `apps/web` renders the console. Lightweight Charts is the only chart implementation, and it never sees a Lighter payload.

A future exchange is a new provider plus a registry entry. The history service, the browser protocol, and the chart stay as they are.

## Active instrument

The API can serve any discovered market. Each browser socket subscribes to one market and one resolution. The console keeps a single selection. The upstream socket subscribes only to channels that still have listeners and resubscribes after a disconnect.

## Time and precision

Candle open times are Unix milliseconds on the wire and UTC `datetime` values internally. The chart receives Unix seconds because that is what Lightweight Charts v5 uses for UTC timestamps. Axis labels and the last-candle clock are formatted in UTC.

JSON numbers from Lighter are parsed with `parse_float=Decimal`, so a value such as `0.3` stays `0.3`. The chart then converts those strings with `Number` because the canvas series API requires JavaScript numbers. The price readout continues to use the decimal string and the instrument's `price_decimals`.

## Live updates

Historical candles are loaded with `setData`. A live candle calls `series.update`, which replaces the bar when the open time matches the last bar and appends it when the open time is newer. Older bars are ignored. A rollover message can contain the closed bar and the new bar; they are applied oldest first. After the browser or the upstream socket reconnects, the console reloads history and replaces the series so a gap is filled without duplicating bars.
