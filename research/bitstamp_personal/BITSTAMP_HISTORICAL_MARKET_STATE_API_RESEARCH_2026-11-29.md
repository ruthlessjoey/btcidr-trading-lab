# Bitstamp historical market-state API research — 29 November 2026

## Executive finding

Bitstamp's official API documentation describes two public market-data surfaces relevant to the historical-status evidence problem:

1. GET /api/v2/markets/ returns the current market list and current state fields, including trading, instant_and_market_orders and market_type. Its description is a current market-list endpoint; the documentation does not say it exposes historical state changes.
2. POST /api/v2/order_data/ returns historical public order events for a specified market for WebSocket gap recovery. It accepts since_id (inclusive MarketEventID) and until_id (exclusive MarketEventID); when omitted, since_id defaults to 24 hours before until_id, and until_id defaults to now. The docs' sample event schema includes order-created and order data fields, timestamps, order type/subtype, etc. It is an order-event stream, not documented as a market-status state-transition ledger.

These are useful research leads, but they do not yet establish a complete, authoritative historical timeline of market trading, matching and instant/market-order enablement for each candidate pair.

## Official documentation facts

### Current market metadata

The official Bitstamp API docs' Market info → Markets section says GET /api/v2/markets/ returns a list of all available markets. Its sample includes:
- market_symbol and name / pair identity
- trading (sample: Enabled)
- instant_and_market_orders (sample: Enabled)
- market_type (sample: SPOT)

Source: https://www.bitstamp.net/api/ (Market info → Markets; endpoint GET /api/v2/markets/).

The changelog says that on 15 October 2024, GET /api/v2/trading-pairs-info/ became obsolete and was replaced by GET /api/v2/markets/; Bitstamp stated it would no longer guarantee the old endpoint after 31 December 2024. This matters when reviewing old integrations or archived evidence: the old endpoint is not a reliable current contract.

### Historical public order events

The official API docs' Public order event data for gap recovery section says POST /api/v2/order_data/ retrieves historical public order events for a specific market to enable gap recovery. It documents:
- market: required market symbol
- since_id: inclusive starting MarketEventID (hex)
- until_id: exclusive ending MarketEventID (hex)
- if since_id is omitted, it defaults to 24 hours before until_id
- if until_id is omitted, it defaults to now

Source: https://www.bitstamp.net/api/ (Public order event data for gap recovery; endpoint POST /api/v2/order_data/).

The example response includes order events such as order_created, an event_id, orderbook source, order data, datetime, microtimestamp, order_type and order_subtype. The page does not document:
- how far back public events remain available;
- whether arbitrary historical MarketEventID ranges can be retrieved across the entire research window;
- maximum range or event-count limits for this public endpoint;
- whether market-level trading/matching/instant-order enable or disable transitions are represented as events;
- a complete per-market state snapshot at every point in time.

The order_data endpoint may help reconstruct book activity or corroborate specific order events, but order activity is not equivalent to venue state. The absence of order events cannot prove that market orders were disabled or that a market was unavailable; the presence of limit order events cannot prove market orders were enabled.

### Status-related API error semantics

The official API response-code table defines:
- 500.010: instant trading for the provided market is disabled;
- 500.011: market trading for the provided market is disabled;
- 500.012: matching blocked for this order book.

Source: https://www.bitstamp.net/api/ (Response codes).

These definitions clarify state categories but are not historical observations and do not provide state-change timestamps.

## Evidence disposition

- Do not use current /markets/ fields as historical state.
- Do not infer continuous market-order availability from order_data event activity or missing events.
- Do not request order_data ranges or any Bitstamp endpoint until data-use/retention rights and the evidence collection method are approved.
- No API endpoint was called for this research note; the work was limited to official documentation inspection.
- The existing Statuspage capture remains a bounded recent-incident feed. Combined with the official API documentation reviewed here, it still cannot establish every trading/matching/market-order state interval for the frozen 2024–2026 window.

## Precise support/export request

Ask Bitstamp Support for an authoritative export or specification covering each frozen spot market (BTC/USD, ETH/USD, XRP/USD, DOGE/USD, SHIB/USD, PEPE/USD, SOL/USD) from first listing through the research end, including:
1. UTC timestamps for first order entry, first matching and first instant/market-order enablement;
2. every interval of trading disabled, matching blocked, post-only/limit-only, market orders disabled or other order-type restriction;
3. whether POST /api/v2/order_data/ contains state-transition events for the market itself, rather than only order book events;
4. public MarketEventID retention, maximum since_id/until_id range, pagination/chunk limits, and whether the full archive can be exported;
5. a signed or otherwise independently verifiable source document and permission to retain the response as research evidence.

Written clarification of personal noncommercial OHLC API use and raw/derived artifact retention remains a separate blocker. Permission to access status metadata does not automatically grant rights to retain OHLC candles.

## Current conclusion

The official API documentation supplies better leads than the Statuspage 50-incident feed, but it does not yet prove complete historical per-market market-order availability. The seven status ledgers remain INCOMPLETE / NOT VERIFIED, the accepted status digest stays unset, and public candle requests remain blocked.


## Status evidence conclusion

The official current-markets and historical order-events APIs are useful leads, not a substitute for full historical per-market trading/matching/market-order state. Until Bitstamp confirms whether order_data exposes market-state transitions and specifies retention/range limits, the event data must not be converted into Enabled/Disabled status intervals. No endpoint has been called.


## 2026-11-09 market state semantics changelog

The current official API page changelog says the markets endpoint now exposes `matching`, and `trading` now means order entry. This explains why the pre-change `trading=Disabled` value cannot distinguish no-matching from full halts. The historical research verifier therefore uses explicit versioned semantics, separate legacy per-state evidence and a conservative full-day ambiguity window for 9 November 2026. No API calls were made.
