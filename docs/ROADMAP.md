# Roadmap

This milestone is the read-only console for one Lighter instrument at a time: discovery, candle history, a live candle stream, and a candlestick chart with volume.

## Next

Add a depth and trades panel for the same selected instrument.

The order book and trade channels are already documented (`order_book/{market_id}`, `trade/{market_id}`). The live hub can subscribe to those channels beside the candle channel, with nonce checks on book deltas and a resubscribe when `begin_nonce` does not match. The chart stays on the candle stream. The headline already has a separate last-trade field, so trade prints can fill it without replacing candle close. Still no orders.

## After that

Store candles in PostgreSQL once a window longer than Lighter's 500-bar response is required. The collector should write the normalized `Candle` model, not the Lighter payload. Introduce the database at that point, not before.

A second exchange waits until the Lighter read path, including depth, has a second real consumer of the provider interface. Do not add an empty adapter for it.
