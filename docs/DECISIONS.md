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

The headline can show a last-trade price, the latest candle close, or the discovery snapshot. They are different fields. `last_trade_price` is the price of the executed print with the greatest timestamp on `trade/{market_id}`. Candle `close` is never copied into it. A stale feed can still show the last retained print, and the label says stale. An invalid feed hides it. The snapshot from `orderBookDetails` is only the value shown before either live value exists.

## Executed volume, USD amount, and book size stay separate

Volume on the flow panel is the sum of trade `size`, which is base quantity, over the selected candle period and no other period. `usd_amount` is shown as a USD total only when every print in that period included one. Price times size is not used to fill a missing `usd_amount`. Resting book size is not added to either number. Candle histogram volume stays the candle `v` field.

## Aggressor side is `is_maker_ask` or unknown

`is_maker_ask` false is an aggressive buy and the taker id is `bid_id`. `true` is an aggressive sell and the taker id is `ask_id`. A missing value or any non-boolean stays unknown. Side is not inferred from candle color or from whether price went up. The public page at `docs.lighter.xyz` names the boolean and does not define it in prose. This mapping is the one required for the trade channel.

## Liquidity uses a live book only

Depth, ratio, and imbalance are computed only while the order book status is `live`. Imbalance is `(bid_volume - ask_volume) / (bid_volume + ask_volume)` inside a configured fraction of mid. The card is labeled with the selected candle period. The depth is the current book, not an average of earlier samples. Best bid and ask are reported separately from that cumulative depth. A syncing, invalid, or disconnected book does not contribute levels. The book engine clears levels on disconnect, so this reading does not have a stale-with-old-numbers state.

## Sweeps and absorption are labeled by their evidence

A confirmed sweep is two or more prints that share a taker order id, a known side, and more than one price, inside the selected candle period. A heuristic sweep is the same shape without that shared id. A single price, or a book move with one print, is not a sweep. Absorption is a candidate when known-side quantity in that same period is mostly one way and the price range stays inside the configured limit. It is confirmed only when timestamped live book samples show the opposing resting size decrease by no more than the executed quantity. If the book was observed and did not decrease, there is no candidate. If the drop is larger than the executed size, or the book was not time-aligned, the candidate stays potential. Neither reading is a buy or sell signal.

## Delta skips unknown sides

Window delta is aggressive buy base quantity minus aggressive sell base quantity over the selected candle period. Cumulative volume delta is the sum of those signed quantities since the instrument was selected. Changing the candle period recomputes the window and does not reset CVD. Changing the instrument does. Prints with an unknown side are skipped. The payload includes the share of prints in the window that had a known side. If the window has prints and none have a side, delta is unavailable.

## Analytical sessions are not exchange hours

Asia, London, and New York are configurable windows on IANA timezones. The initial profile uses the cash-FX session clocks in local time: Tokyo 09:00–18:00 `Asia/Tokyo` (00:00–09:00 UTC; Japan does not apply daylight saving, so that UTC span does not move), London 08:00–17:00 `Europe/London`, and New York 08:00–17:00 `America/New_York`. Those bounds come from the session clocks described in foreign-exchange primers, not from a Lighter notice and not from a verified COMEX or LBMA calendar. The product therefore calls them analytical windows. It does not mark the Lighter perpetual closed when a window ends. A reference calendar stays unverified until a primary schedule is checked. Instants are stored as UTC milliseconds. Display uses the session timezone and a user-selected IANA zone. There is no fixed UTC offset in the profile. Daily and previous-day levels use UTC calendar days, and the UI names them that way so they are not read as an official gold futures session.

Session open, high, low, close, and base volume come from normalized candles whose entire bar sits inside the window. A missing bar is left missing. A bar that crosses the start or the end is left out. An active window is provisional. VWAP is the trade-tape VWAP only when the caller says that tape covers the window. Otherwise it is the volume-weighted typical price of those candles and is labeled a candle approximation.

The level request uses 15-minute candles, 500 bars. That span covers the previous UTC day and the analytical windows. It is coarser than a one-minute chart on purpose: the candle cap cannot cover a full previous day at one minute. Candle history does not cache. `GET /api/sessions` keeps a small in-process cache of that 15-minute read, keyed by exchange, market id, and resolution. Entries expire, the map has a fixed size, and a failed fetch is not stored. Chart candle requests stay uncached.

## Quote volume is grouped by quote asset

`daily_quote_token_volume` is denominated in `quote_asset_id`. There is no verified USD volume on this payload, so the initial selection never sorts those numbers across quote assets.

## Order book continuity uses nonce, not offset

Lighter's order book channel sends a snapshot on `subscribed/order_book`, then changed levels on `update/order_book`. A level's size is the new total, and zero removes it. `begin_nonce` must equal the previous `nonce`. `offset` belongs to the API server and is not continuous, so it is not a sequence check. When the chain breaks, the book is invalidated and the hub unsubscribes and subscribes again. The next snapshot is the first live book.

## The browser receives book state, not deltas

Candle fan-out can drop the oldest queued message. An order book cannot. The hub stores one latest book per browser socket. That message is a full state with a status. Levels are included only when the status is `live`, so a client that falls behind cannot keep an invalid book on screen.

## No trading surface

There is no order endpoint, signer, key, or wallet client. The dependency set is the read path only.
