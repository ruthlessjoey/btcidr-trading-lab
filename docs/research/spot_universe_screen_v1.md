# Spot universe screen V1

Status: research-only deterministic screening contract.

## Purpose

Reduce the research search space before running strategy hypotheses. The
screen is deliberately conservative: it excludes non-spot instruments,
unapproved venues and quote assets, inactive markets, stablecoin bases,
common leveraged/inverse token suffixes, thin 24-hour activity, wide spreads,
insufficient history, stale snapshots, and duplicate venue/symbol identities.

## Initial policy used by the isolated tests

- Venue allowlist in the first live adapter: Binance public spot market-data host only. Kraken is excluded until its data-use terms are clarified.
- Quote allowlist: USDT and USDC.
- Minimum reported 24-hour quote volume: 1,000,000 quote units.
- Minimum reported 24-hour trade count: 1,000.
- Maximum observed top-of-book spread: 50 basis points.
- Minimum first-available daily-candle history: 30 days (a conservative lower bound, not an asserted official listing date).
- Maximum snapshot age: 120 seconds.
- Future timestamp tolerance: 5 seconds.
- Excludes configured stablecoin base assets and common leveraged/inverse suffixes.

These are conservative research-screen defaults for a first candidate filter,
not universal liquidity guarantees, not venue-verified fee assumptions, and
not a claim that a screened market is safe to trade. Thresholds require
calibration against each venue's quote denomination and market microstructure.
The initial allowlist does not imply that any particular venue adapter or data
retention right has been approved.

## Contract and hard boundaries

`screen_market` and `screen_universe` consume caller-supplied snapshots only.
They perform no network requests and persist nothing. The separate Binance scanner
uses only bounded unauthenticated GETs to `data-api.binance.vision` and keeps
results in memory; it prints aggregate counts only, with no raw data or symbol list. Output `SCREEN_PASS`
means only that supplied metadata passed this initial screen. It does not
authenticate the provider, establish data rights, admit historical candles,
prove point-in-time listing continuity, validate token contracts, or establish
market depth beyond the supplied top-of-book snapshot.

Every result permanently sets `research_admitted`, `paper_eligible`, and
`execution_authorized` to false. A separate rights/provenance admission gate,
historical dataset integrity checks, strategy evaluation, and the existing M6
risk authority remain mandatory. This module has no order, wallet, or LIVE
execution code and must not be used to bypass protected risk modules.

## Validation

The isolated unittest suite covers spot-only enforcement, venue/quote
allowlists, activity and spread thresholds, freshness, history age, malformed
metrics, stablecoin/leveraged exclusions, duplicate identities, deterministic
ordering, and fail-closed policy validation. CI is configured for Python 3.11
and 3.13. Passing synthetic tests is mechanical contract evidence only, not
market performance evidence.


## Read-only Binance scanner

The companion \`markets.research.binance_spot_universe\` module fetches only
unauthenticated public market-data GETs from \`data-api.binance.vision\`:
\`exchangeInfo?permissions=SPOT\`, 24-hour ticker, book ticker, and at most 200
single-symbol daily-kline requests to obtain the earliest available candle.
The earliest available candle is a conservative lower bound on available
history, not a verified exchange listing date.

The scanner applies the same configurable policy, keeps all market records in
memory, emits aggregate counts/rejection codes only, and writes no dataset,
artifact, file, or database. It reports the number of possible strategy-market
research arms using the existing six-family research registry. These are
research hypotheses only, not autonomous bots or orders.

The strict transport accepts only the exact Binance public market-data host,
HTTPS, five approved GET paths, bounded query shapes (ticker batches of at most
100 symbols and one first-candle kline), no redirects, and responses up to
4 MiB. Ticker batches avoid unbounded all-market payloads. Ticker timestamps
are checked against a fresh Binance server-time request made after the ticker
and book snapshots, avoiding stale exchangeInfo clock references. It rejects all Tokocrypto hosts, all Binance trading
hosts, authenticated endpoints, arbitrary paths, and unbounded kline queries.
Kraken remains excluded from this live scanner pending clarified data-use terms.

The workflow runs isolated offline tests on Python 3.11/3.13 and performs a
non-blocking, read-only public scan on branch pushes. The live scan does not
publish raw market data or symbol lists. A scan pass is not historical-data
admission, a strategy result, PAPER authorization, or proof of profitability.


The scanner obtains Binance server time after the exchange metadata and batched
ticker/book snapshots. It compares ticker close timestamps against that later
server-time response, not the earlier exchangeInfo response, to avoid false
future-timestamp rejections caused by request ordering.
