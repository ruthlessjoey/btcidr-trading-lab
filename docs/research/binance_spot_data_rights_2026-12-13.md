# Binance Spot data-source rights and execution boundary

Date reviewed: 13 December 2026
Scope: public documentation and maintainer clarification. No credentials, account endpoints, trading endpoints, or paid services are used.

## Decision

Use two separate data lanes:

1. **Public Spot REST market data** from `data-api.binance.vision` may support current market discovery and PAPER-only validation under the applicable Binance API Market Data Terms. The scanner is unauthenticated, read-only, bounded to four public endpoints, and does not persist raw market data.
2. **Historical archive datasets** from `data.binance.vision` are a separate product governed by Binance Vision Dataset Terms. Those terms permit algorithmic historical backtesting only for purely personal, non-production research, while prohibiting use of the datasets for live proprietary trading execution, automated commercial order generation, or compensated signal distribution.

Do not treat the two sources or their permissions as interchangeable.

## Public REST API: data-api.binance.vision

The official Binance Spot REST documentation identifies `https://data-api.binance.vision` as the base endpoint for public market-data-only requests and classifies public market data as security type `NONE` (no API key required).

Sources:
- https://github.com/binance/binance-spot-api-docs/blob/master/rest-api.md
- https://developers.binance.com/en/docs/products/spot/faqs/market_data_only

A Binance public-data maintainer clarification in issue #502 distinguishes live REST/WebSocket market data, governed by applicable API Market Data Terms of Use, from historical archives governed by Vision Dataset Terms.

Source:
- https://github.com/binance/binance-public-data/issues/502

**Implementation boundary:** the new scanner uses only unauthenticated GET requests to `exchangeInfo`, `ticker/24hr`, `ticker/bookTicker`, and a bounded first-candle `klines` query. It refuses Binance trading hosts, authenticated endpoints, Tokocrypto hosts, redirects, unbounded symbol batches, and oversized responses. It writes no raw market records or symbol lists. Its output is a metadata-screen result only and remains non-executable.

The REST API terms still apply. This assessment does not assert commercial permission, unrestricted retention, or permission to place orders. Review the current API terms before any use beyond private PAPER research.

## Historical archives: data.binance.vision

The Binance Vision Dataset Terms (version 1.0, last updated 26 August 2026) state that the archives are provided under `CC BY-NC-SA 4.0`. Clause 4.1 permits algorithmic historical backtesting for purely personal, non-production research. Clause 4.2 prohibits using the datasets for live proprietary trading execution, automated commercial order generation, or signal distribution to third parties for compensation. Clause 4.3 prohibits commercial exploitation of the datasets or derivative feeds. Clause 4.5 requires attribution and the identical licence for redistributed derivative works. Clause 2.4 states that derived data, charts, models, and analytical indicators are governed by the terms.

Source:
- https://github.com/binance/binance-public-data/blob/master/TERMS_AND_CONDITIONS.md

**Implementation consequence:** archive-derived datasets, hypotheses, parameters, and models must be tagged `NONCOMMERCIAL_PERSONAL_RESEARCH_ONLY`. They may support private historical backtesting and PAPER research, but they must never be promoted to live proprietary execution or commercial signal generation under this licence. Keep source attribution and the applicable licence with the evidence manifest. Do not redistribute the raw archives or derived artifacts outside the licence.

If future live personal trading is ever considered, archive-derived models are not eligible. That requires a separately sourced and independently validated model under an applicable licence, or written permission from Binance. LIVE remains disabled regardless.

## Other providers

- **Kraken:** excluded from this scanner until the exact data-use and retention terms are independently clarified.
- **Tokocrypto:** existing project approval remains limited to unauthenticated GET candles from `www.tokocrypto.site/api/v3/klines`; no other Tokocrypto host or endpoint is approved here.

## Evidence and remaining questions

- The official REST documentation confirms the public market-data-only endpoint and public endpoint security classification.
- The Binance public-data repository publishes a separate historical dataset licence and its explicit personal non-production research scope.
- The maintainer clarification is useful context, not a substitute for reviewing the current binding API Market Data Terms.
- The precise treatment of any future historical REST query, long-term caching, model transfer, or personal live execution must be confirmed from the applicable API terms or in writing before changing the current PAPER-only boundary.
- No source in this document establishes profitability, market safety, or execution readiness.

## Status

- Current public REST market scanner: **READ-ONLY; PAPER RESEARCH ONLY**.
- Historical archive use: **PERMITTED ONLY FOR PRIVATE PERSONAL NON-PRODUCTION BACKTESTING UNDER THE DATASET TERMS**.
- Archive-derived model promotion to live proprietary execution: **PROHIBITED UNDER THE REVIEWED TERMS**.
- Kraken live scanner: **EXCLUDED PENDING RIGHTS REVIEW**.
- TMM LIVE execution: **DISABLED**.
- Profitability: **NOT ESTABLISHED**.

This is a technical source-rights assessment, not legal advice.


## Clarification: public Spot REST API candles

The official Spot REST documentation lists `GET /api/v3/klines` among the public market-data endpoints available through `https://data-api.binance.vision`. The endpoint is public market data and does not require authentication.

Sources:
- https://github.com/binance/binance-spot-api-docs/blob/master/faqs/market_data_only.md
- https://github.com/binance/binance-spot-api-docs/blob/master/rest-api.md

In Binance's public-data repository issue #502, a Binance maintainer clarified on 7 December 2026 that public REST/WebSocket market data is governed by the applicable API Market Data Terms of Use and Binance Terms of Use, not the Vision Dataset Terms; the maintainer stated that users may collect it, train their own models, and trade on their own Binance account, subject to those terms:
- https://github.com/binance/binance-public-data/issues/502

Implementation consequence:
- The project may retrieve public daily Spot klines from `data-api.binance.vision` for private PAPER research, subject to current API terms and rate limits.
- The new history adapter uses only unauthenticated GET `/api/v3/klines` and `/api/v3/time`, up to 1,000 daily candles per symbol, and keeps records in memory only. It rejects missing daily intervals and excludes the currently forming candle.
- No data is written to disk, committed to GitHub, or emitted in CI logs. Only aggregate counts and a dataset digest may be reported.
- This does not authorize use of `data.binance.vision` historical archive files under the REST API terms. Archive-derived models remain restricted to private personal non-production backtesting under the separate Vision Dataset Terms.
- The maintainer clarification is not a substitute for reviewing the binding current API Market Data Terms. No commercial use, redistribution, or third-party signal service is authorized by this project assessment.
