# Roadmap

This milestone is the read-only console for one Lighter instrument at a time: discovery, candle history, a live candle stream, a candlestick chart, the selected instrument's order book, and a market-flow panel from executed trades and that book.

The order book stays on `order_book/{market_id}`. Nonce checks invalidate a broken book, and a new snapshot is required before it is live again. Executed trades arrive on `trade/{market_id}`. The flow panel reads those prints and a live book. It does not place orders.

## Next

Store candles in PostgreSQL once a window longer than Lighter's 500-bar response is required. The collector should write the normalized `Candle` model, not the Lighter payload. Introduce the database at that point, not before.

A second exchange waits until the Lighter read path, including depth, has a second real consumer of the provider interface. Do not add an empty adapter for it.
