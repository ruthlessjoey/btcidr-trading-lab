# Bitstamp historical market-status evidence research

**Research date:** 2026-11-29  
**Scope:** static inspection of official Bitstamp public documentation and listing announcements only. No API requests, data downloads, credentials, or account access.

## 1. Current API status semantics — official documentation

Bitstamp's API changelog dated 2026-11-09 states that `GET /api/v2/markets/` now exposes a separate `matching` field and that `trading` reports order entry:

- Operational: `trading=Enabled`, `matching=Enabled`.
- No-matching halt: `trading=Enabled`, `matching=Disabled`; limit orders can be placed/cancelled, but instant and market orders are rejected.
- Full halt: `trading=Disabled`, `matching=Disabled`.

This resolves current field semantics, but it is a current-state API description. It does not supply historical status intervals for 2024–2026. A current endpoint response cannot be projected backwards into historical market eligibility.

Source: https://www.bitstamp.net/api/

## 2. Historical public order-event endpoint is not a market-status ledger

The same official API changelog records a 2026-02-16 `POST /api/v2/order_data/` endpoint for historical public order-event gap recovery. The documentation lists X-Auth authentication headers and `since_id` / `until_id` event-ID bounds; if `since_id` is omitted, the default is only 24 hours before `until_id`.

This endpoint:
- requires authentication;
- is a public order-event gap-recovery interface, not a historical market-status endpoint;
- does not establish listing, matching-enable, or instant/market-order-enable timestamps;
- is not used by this project.

No credentials were requested or used, and no request was made.

Source: https://www.bitstamp.net/api/

## 3. SHIB/USD — partial timestamps established

Bitstamp's official listing schedule gives:
- Post-only order entry: 2022-06-07 07:00 UTC (Unix 1654585200).
- Limit-only matching: 2022-06-07 11:00 UTC (Unix 1654599600).
- Full trading / all order types: only after sufficient liquidity; no exact activation timestamp is provided.

The evidence manifest now records the first two timestamps. The first market-order-enable timestamp, eligible start, continuous status intervals, source snapshot hash, and independent review remain missing.

Source: https://blog.bitstamp.net/post/shib-listing/

## 4. SOL/USD — partial timestamps established

Bitstamp's official listing schedule gives:
- Post-only order entry: 2022-08-23 07:00 UTC (Unix 1661238000).
- Limit-only matching: 2022-08-23 11:00 UTC (Unix 1661252400).
- Full trading / all order types: only after sufficient liquidity; no exact activation timestamp is provided.

The evidence manifest now records the first two timestamps. The first market-order-enable timestamp, eligible start, continuous status intervals, source snapshot hash, and independent review remain missing.

A separate 2023 notice suspended SOL trading for US customers only. That is jurisdiction-specific and must not be misrepresented as a global market halt.

Sources:
- https://blog.bitstamp.net/post/sol-and-dot-are-now-available/
- https://blog.bitstamp.net/post/important-update-halt-of-axs-chz-ex-ny-mana-matic-near-sand-and-sol/
- https://blog.bitstamp.net/post/were-listing-pepe-and-relisting-sol-in-the-usa/

## 5. PEPE/USD — listing date only

Bitstamp's official 2024-02-13 announcement lists PEPE/USD and PEPE/EUR globally, excluding the US and Singapore. A separate US availability announcement was published 2024-11-29.

Neither source gives the exact first full market-order-enable timestamp or a continuous historical matching/status ledger. The manifest therefore retains the announcement date but does not invent an eligible-start timestamp.

Sources:
- https://blog.bitstamp.net/post/bitstamps-new-listings-lmwr-pepe-blur-and-vext/
- https://blog.bitstamp.net/post/were-listing-pepe-and-relisting-sol-in-the-usa/

## 6. Gate disposition

The following remain unchanged:
- Data rights: `NOT_VERIFIED`.
- Independent review: `NOT_VERIFIED`.
- Source snapshot SHA-256 values: null until immutable official snapshots are captured.
- Historical market-order-enable timestamps: incomplete.
- Continuous status intervals: empty.
- Accepted evidence digest: unpinned.
- Public research: blocked before the first provider request.

The partial SHIB and SOL timestamps are source-derived facts, not a complete eligibility attestation. No status interval or market-order eligibility has been inferred from a listing notice.


## Evidence-capture integrity amendment (2026-11-29)

The official listing/API research claims are now paired with 13 small structured evidence extracts under `evidence/source_captures/`. The manifest binds every extract to a local relative path and SHA-256. Offline verification confirms the exact capture bytes, rejects traversal/symlinks and enforces a 64 KiB bound. These extracts preserve short supporting passages and limitations; they are not full HTML copies and do not replace checking the official URL during independent review.


## Official Statuspage incident-history evidence (2026-11-29)

The official Bitstamp Statuspage API endpoint `https://status.bitstamp.net/api/v2/incidents.json` was inspected. Its response exposed 50 recent incident records spanning 2024-03-02 through 2026-11-04 (page metadata last updated 2026-11-28). The response is not established as a complete archive of all incidents since 2024.

Within that returned set, five records explicitly report exchange-wide trading halts or a platform-wide no-matching period during the frozen research window:

- 2024-03-29 10:27:42 UTC: all-market trading halt; trading restored 11:08:05 UTC.
- 2024-04-15 06:12:34 UTC: all-market trading halt; trading restored 06:29:48 UTC.
- 2024-12-07 02:07:40 UTC: platform-wide disruption; at 04:00:39 UTC the update said services were operational except trading, which remained in no-matching; trading restored 04:38:15 UTC.
- 2025-10-17 12:27:11 UTC: all-market trading halt; trading restored 13:03:48 UTC.
- 2026-08-05 09:14:41 UTC: all-market trading halt; post-only mode was reported at 09:43:48 UTC; full trading restored 09:53:24 UTC.

The extract explicitly excludes derivative-only incidents where Bitstamp stated spot markets were operational, a named AVAX/USD-PERP and ADA/USD-PERP halt, a TRUF-only halt, and a deposits/withdrawals incident where trading was stated not to be impacted.

These events prove specific interruptions within the returned Statuspage history. They do not establish per-pair market-order state or uninterrupted eligibility outside those events. The evidence manifest references the extract for all seven candidate markets as supplementary source evidence only; it does not add synthetic status intervals. Every market's continuous status ledger remains incomplete and NOT VERIFIED.


## Future-version simulator guard (29 November 2026)

An isolated V1 market-order availability mask and optional simulator parameter have been added to PR #258. The helper requires a complete, contiguous SPOT status interval timeline over the exact candle window and permits fills only at candle opens where trading, matching and instant/market orders are all explicitly Enabled. It rejects unknown values, gaps, overlaps, non-SPOT intervals, unaligned hourly candles and missing evidence source IDs.

This does not turn the Statuspage incident extract into a per-market ledger. No accepted complete status timeline is currently available for the seven preregistered markets. The optional mask is not wired into frozen V2; using it for a future experiment needs a new versioned evidence schema, preregistration and independent review. PR #258 exact-head run #346 passed 144/144 offline tests on Python 3.11 and 144/144 on Python 3.13; public research was skipped.


### Exact documentation-head CI confirmation — 29 November 2026

The latest PR #258 head after the README and historical-evidence note were updated is c8ec54f3f5c93335bf6374db9a967965c4f16c01. PR #258 PR-synchronization run #349 (https://github.com/ruthlessjoey/btcidr-trading-lab/actions/runs/46196567794) passed append-only registry verification and all offline test discovery: 144/144 on Python 3.11 and 144/144 on Python 3.13. The public-research job remained skipped. PR #258 remains open/draft/unmerged.


## Future-version status timeline verifier V1 (29 November 2026)

Added a separate offline verifier for complete per-market status timelines that include both Enabled and Disabled intervals. It checks all seven frozen symbols and pair identities, the first full market-order-enable timestamp and derived eligible hourly start, complete contiguous interval coverage to the frozen end, explicit order-state values, SPOT-only status, status-source and listing-source evidence types, HTTPS host allowlists, capture path and symlink boundaries, 64 KiB capture cap, snapshot SHA-256 and capture identity, affirmative personal noncommercial rights status, and two distinct reviewers bound to the same evidence digest. Market orders cannot be marked Enabled while trading or matching is Disabled.

The expected evidence digest is intentionally unpinned and no actual manifest or status data is supplied. The new verifier is a future-version contract only; synthetic unit fixtures do not attest to any Bitstamp market. The V2 point-in-time gate and current research runner are unchanged and continue to block public candle requests. The availability mask output itself now explicitly says it does not authenticate source evidence and must not be treated as verified without the separate verifier.

PR #258 exact-head run #378 passed append-only registry verification and 162/162 offline tests on Python 3.11 and 162/162 on Python 3.13. Public-research job skipped.


## Independent reviewer cryptographic trust-root correction (29 November 2026)

The future status-timeline verifier now rejects unsigned reviewer names/checkboxes. Each reviewer signs a canonical, domain-separated message binding their reviewer ID, the exact evidence digest, ACCEPTED status and all required review dimensions with Ed25519. Signatures are verified by OpenSSL `pkeyutl`. Two reviewer IDs must resolve to distinct trusted public-key fingerprints.

Trusted public keys are stored separately from the evidence manifest in a canonical `TRUSTED_REVIEWERS_V1.json` trust registry. Its SHA-256 is compared against verifier constant `EXPECTED_REVIEWER_REGISTRY_SHA256`; the public verifier no longer accepts caller-selected expected registry hashes. This constant remains unset, no real keys or registry are committed, and the verifier fails closed until identities and keys are verified and approved out-of-band. Unit tests generate ephemeral test-only keys and temporarily pin their registry in-process. The live loader never accepts those keys.

PR #258 exact-head workflow run #453 passed 182/182 offline tests on Python 3.11 and 182/182 on Python 3.13. Append-only registry check passed; public research skipped.


## Historical Statuspage feed coverage boundary (29 November 2026)

The captured Bitstamp public Statuspage response contains 50 incident records and its returned time span runs from 2024-03-02 to 2026-11-04. Atlassian's official generic Statuspage API documentation describes the `/api/v2/incidents.json` endpoint as returning the 50 most recent incidents, not an exhaustive archive (https://status.atlassian.com/api, “Incidents” → “All incidents”). This is contextual Statuspage documentation and not a Bitstamp-specific contractual claim; the Bitstamp response is consistent with it. See `BITSTAMP_STATUSPAGE_HISTORY_COVERAGE_RESEARCH_2026-11-29.md`.

The frozen research window begins 2024-01-01, before the oldest returned incident. No documented date-range pagination or exhaustive history endpoint has been established. The existing five exchange-wide halt/no-matching events prove specific interruptions only; absence of other returned incidents is not evidence of continuous pair availability. All seven pair-specific continuous ledgers remain INCOMPLETE / NOT VERIFIED.


## Exact-head verifier regression evidence

PR #258 head `719d7d970ec516c4ee139509e580369d519308b5` passed workflow run #469 (https://github.com/ruthlessjoey/btcidr-trading-lab/actions/runs/46206272087): 185/185 offline tests on Python 3.11 and 185/185 on Python 3.13. This includes production loader rejection while the reviewer trust-root hash remains unset. Append-only ledger validation passed; public-research was skipped.


## Additional official Bitstamp API evidence lead — market state and historical order events

The official API docs now inspected for this question describe GET /api/v2/markets/ as a current market list exposing trading, instant_and_market_orders, and market_type fields; no historical state timeline is described. The same docs describe POST /api/v2/order_data/ as historical public order events for WebSocket gap recovery, with inclusive since_id and exclusive until_id; omitted since_id defaults to 24 hours before until_id, and omitted until_id defaults to now. The response sample contains orderbook order events and order timestamps, not an explicit market-status transition schema. Retention, arbitrary archive coverage and market-state event support are undocumented. Error codes 500.010, 500.011 and 500.012 describe instant trading disabled, market trading disabled, and matching blocked, but provide no historical observations.

See BITSTAMP_HISTORICAL_MARKET_STATE_API_RESEARCH_2026-11-29.md. No API endpoint was called. The official docs are a lead for a written support/export request; no status timeline is inferred from order events.


## API research and exact-head verifier test confirmation

See BITSTAMP_HISTORICAL_MARKET_STATE_API_RESEARCH_2026-11-29.md for the official Bitstamp /markets and /order_data API documentation findings. Neither documented surface establishes a complete historical market-status timeline; no endpoint was called.

PR #258 current head `0041b2daad8f2ac8033ede9cfe90e851be469cbf` passed run #491 (https://github.com/ruthlessjoey/btcidr-trading-lab/actions/runs/46207009089): 193/193 on Python 3.11 and 193/193 on Python 3.13; append-only registry PASS; public-research SKIPPED.


## 2026-11-09 semantics change requires versioning of historical states

The official Bitstamp API changelog entry dated 2026-11-09 says GET /api/v2/markets/ gained `matching` and `trading` now reports order entry. Under current docs, no matching means trading Enabled / matching Disabled, with instant and market orders rejected. Before that change, `trading` was Disabled during no-matching trade halts as well as full halts. Therefore a historical single `trading=Disabled` value is ambiguous and cannot be used to infer matching or market-order state. This matters to the frozen window ending 2026-11-01, which is entirely pre-change.

The future V1 verifier now requires `status_semantics_version`, an official market-state semantics source, and three separate field-specific source references for each legacy interval (order entry, matching, instant/market orders). Reviewers sign the `reviewed_status_semantics` flag. The full 9 November UTC date is conservatively blocked due to the absent exact rollout time; post-change semantics start no earlier than 2026-11-10T00:00Z. Missing state evidence is never inferred. See `BITSTAMP_MARKET_STATE_SEMANTICS_CHANGE_2026-11-09.md`.

PR #258 exact-head run #517 (https://github.com/ruthlessjoey/btcidr-trading-lab/actions/runs/46207722813) passed 206/206 tests on Python 3.11 and 206/206 on Python 3.13; append-only registry PASS; public research SKIPPED.
