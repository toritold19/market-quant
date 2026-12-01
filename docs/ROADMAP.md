# Roadmap

This milestone is the read-only console for one Lighter instrument at a time: discovery, candle history, a live candle stream, a candlestick chart with volume, and the selected instrument's order book.

The order book is maintained on `order_book/{market_id}` beside the candle channel. Nonce checks invalidate a broken book, and a new snapshot is required before it is live again. The chart stays on the candle stream. There is a small debug readout for the book, not a depth panel. Still no orders.

## Next

Add the trades stream for the same selected instrument.

`trade/{market_id}` is documented and is not subscribed yet. The headline already has a separate last-trade field, so trade prints can fill it without replacing candle close. Still no orders.

## After that

Store candles in PostgreSQL once a window longer than Lighter's 500-bar response is required. The collector should write the normalized `Candle` model, not the Lighter payload. Introduce the database at that point, not before.

A second exchange waits until the Lighter read path, including depth, has a second real consumer of the provider interface. Do not add an empty adapter for it.
