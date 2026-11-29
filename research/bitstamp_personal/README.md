# Bitstamp personal spot-data research

This is an isolated, noncommercial research-only workstream. It uses unauthenticated public Bitstamp SPOT market metadata and 1-hour OHLC candles. It does not access an account, credentials, wallet, order endpoint, private API or live trading.

## Data rights and storage
Bitstamp's API documentation identifies the public markets and OHLC endpoints and states that companies using Bitstamp exchange data for their own commercial purposes must obtain a commercial Data License Agreement. This branch is limited to personal, noncommercial research, with no raw-data redistribution. Any commercial product, signal distribution or resale requires a separate written license assessment and approval.

Sources:
- https://www.bitstamp.net/api/
- https://www.bitstamp.net/fee-schedule/

The GitHub Actions workflow keeps candles in runner memory, emits only summary metrics and hashes, and uploads no dataset artifact. It does not retain raw provider data.

The public API documentation states that companies using Bitstamp exchange data for their own commercial purposes must contact Bitstamp and sign a commercial-use Data License Agreement. That statement is not treated here as a blanket grant of personal-use rights or permission for a future commercial product. Any commercial use, redistributed dataset, paid signal or production integration remains blocked pending a separate written rights assessment and approval.

## Preregistered research

Preregistration ID: `BITSTAMP_PERSONAL_SPOT_RESEARCH_2026-11-27_V2_5FOLD`. The runner rejects date, candidate-universe, minimum-market and meme-market requirement overrides; any design change must be versioned and frozen before a new data request.
- Symbols: BTC/USD, ETH/USD, XRP/USD, DOGE/USD, SHIB/USD, PEPE/USD and SOL/USD where Bitstamp currently exposes a SPOT market.
- Interval: 1 hour; closed candles only.
- Period: first eligible candle opens at 2024-01-01 00:00 UTC; last eligible candle closes no later than 2026-11-01 00:00 UTC.
- Strategies: fixed SMA20/50 long-only trend; fixed RSI14 long-only mean reversion (enter below 30, exit above 55); buy-and-hold is a baseline only.
- Evaluation: 40% initial training history followed by five expanding-training, chronological OOS test folds; 50-bar embargo before each test fold and between test folds. Each fold reserves the immediately following candle for explicit next-open terminal liquidation; that liquidation candle is excluded from OOS test indices. No parameter tuning is performed.
- No parameter search, no tuning on validation or holdout, all preregistered strategies reported.
- Execution: signal at candle close, execute at next candle open; maximum participation 5% of prior-hour base volume.
- Costs: 16 bps taker fee per side as a documented public API example (not the user's actual fee tier); assumed spread/slippage scenarios are reported separately. These are assumptions, not historical order-book observations.
- Drawdown reporting includes close-to-close marks and a worst-case high-first-then-low OHLC path after the next-open execution decision. The top-level maximum drawdown uses that conservative peak-to-trough mark; actual intrabar sequencing, liquidity and stop/market execution are not known from OHLC data, so this is an upper-bound assumption rather than tick-level execution simulation.
- Long-only spot, no shorts, leverage, margin or derivatives.

## Fail-closed conditions
- Only exact HTTPS host www.bitstamp.net and documented public markets/OHLC paths.
- No redirects, no credentials, no cookies, strict TLS, 4 MiB response cap, duplicate-key JSON rejection, 1000-row page cap and bounded pagination.
- Only SPOT markets; exact market identity must match.
- Duplicate candles, invalid OHLC, gaps, insufficient history or market identity mismatch block the affected backtest.
- No raw data artifacts or dataset publication.

## Important limits
This is exploratory research, not an installable trading system. The workflow does not place orders. Results do not establish profitability, high win rate, independent validation or production readiness. A missing/unsupported meme-coin market is reported; the script does not substitute another asset silently.


## Terminal return valuation

A segment that ends with an open long position reports mark-to-market return and the marked value of the remaining inventory separately. The `net_return_pct` field is null unless the segment ends flat, because the simulator does not invent a terminal exit fill or liquidation cost. The mark-to-market return is after costs on the fills that were actually simulated, not a realized liquidation return.


## Walk-forward segment state

Train, validation and holdout each begin with a separate flat research account. Rolling indicators can use prior historical candles for warmup, but stateful strategy targets (such as RSI's hold-until-exit rule) reset to flat at each segment boundary. No position target from the prior segment is inherited.


- Every OHLC page's returned pair identity is normalized and compared to the exact requested market symbol before candle rows are accepted; a stable but wrong pair is rejected.


## Fail-closed multi-fold promotion screen

`promotion_gate.py` checks completed fold summaries against frozen defaults: >=5 ordered non-overlapping OOS folds; positive net return in >=60% of folds; beats same-cost buy-and-hold in >=60% with positive mean excess; positive mean net return and positive mean return at 2x costs; >=60% positive folds at 2x costs; max drawdown <=20% per fold; profit factor >=1.20 per fold; DSR >=0.95 per fold; positive paired block-bootstrap excess-return lower bound per fold; >=30 closed trades and >=100 observations aggregate. Every fold must use the same dataset SHA-256 and append-only registered-trial count. A 2x-cost return cannot exceed its same-signal base-cost return.

The gate does not run strategies or calculate DSR/bootstrap statistics. A pass means only `ELIGIBLE_FOR_INDEPENDENT_HUMAN_REVIEW_NOT_PROVEN_PROFITABLE`; it never enables PAPER/LIVE. Dataset/preprocessing hash provenance, untouched status, embargo, statistics and actual costs still require independent verification. Run offline tests with `python -m unittest discover -s research/bitstamp_personal -p 'test_*.py' -v`.


### Additional promotion evidence binding

Every fold must also use identical SHA-256 hashes for the frozen cost model and strategy configuration. Candidate and same-cost benchmark returns must be explicitly tagged `REALIZED_NET_AFTER_COSTS_TERMINAL_FLAT`, and the terminal position must be `FLAT`. This prevents an open-position mark-to-market result from being silently passed off as a realized net return. The gate still relies on independent verification that the hashes bind to the actual source/configuration and that benchmark liquidation uses the same documented execution rules.


## Five-fold walk-forward execution (V2)

The runner now uses 40% initial training history, five expanding-training OOS folds in the next 50%, and reserves the final 10% as an untouched holdout. Every fold starts with a flat research account, uses causal prior-close indicator warm-up, enters only from next-open signals, and reserves the next candle after the test interval for explicit terminal liquidation at that candle's open with the same modeled fee/spread/slippage. The liquidation candle is not included in the fold's test index range. Fifty additional candles are embargoed before the next fold and before the untouched holdout. The final 10% is not backtested, summarized or used for threshold selection.

The 2x-cost replay doubles every cost component, including the per-side fee, half-spread and slippage, while preserving the exact same signals and candles. The fold runner reports base and 2x cost results but remains non-promotable until DSR and paired block-bootstrap statistics are computed and independently verified.


The V2 walk-forward schedule and cost stress supersede the earlier 60/20/20 split and prior non-doubled stress assumptions for future research runs. The historical V1 specification is retained for traceability.


## Statistical evidence (offline, deterministic)

`statistical_evidence.py` implements a dependency-free Deflated Sharpe probability and paired circular moving-block bootstrap lower confidence bound from per-period strategy and same-cost benchmark returns. DSR uses sample Sharpe, skewness, non-excess kurtosis, completed-trial Sharpe dispersion and the complete append-only registered-trial count. The bootstrap resamples paired return differences in circular blocks; defaults are 24 hourly observations, 5,000 replicates, 95% confidence and a fixed seed.

These calculations are screening evidence, not independent verification. Trial-registry completeness, candidate inclusion, return-series provenance, dependence assumptions and bootstrap block length still require review. No provider access or strategy execution is performed by this module.


The V2 planner requires at least 6,000 contiguous hourly candles to preserve a minimum 1,500-bar initial training window, five OOS folds of at least 500 bars each, all 50-bar embargoes and the final untouched 10% holdout. The final holdout is explicitly reported as `RESERVED_UNTOUCHED_NOT_EVALUATED`.


## Integrated fold-level statistical screening

The V2 runner derives per-candle portfolio returns internally, computes Deflated Sharpe and paired moving-block bootstrap evidence for each strategy in each OOS fold, then submits summaries to `promotion_gate.py`. Return vectors are removed before final JSON serialization. Candidate and same-cost buy-and-hold must both be realized and terminal-flat. Each fold is bound to runner/preregistration source hash, cost-model hash, dataset hash and registered-trial count.

A failed threshold is labeled `REJECT_OR_RESEARCH_MORE`; missing or invalid statistical evidence is `BLOCKED_STATISTICAL_EVIDENCE_INCOMPLETE`. A pass only permits independent human review. The final 10% holdout remains untouched. The current DSR calculation uses completed strategy series for the market plus the full registered-trial count; independent review must reconcile completed series with the append-only global trial registry before any promotion.


## Complete global DSR trial universe

The runner now fetches all preregistered markets into memory, generates each market's five fold return series, and only then calculates DSR. Each fold's DSR trial-series input contains every preregistered market-strategy combination; the count must exactly equal the append-only registered-trial count. If any selected market fails to produce five valid folds, all market promotion screens are blocked as statistically incomplete. The final output still removes per-period return vectors.


## Append-only registered-trial ledger

`experiment_registry.jsonl` registers all 14 V2 market × strategy combinations before data collection. The runner derives registered-trial count and SHA-256 from this ledger, not from the subset of markets available. Missing market data blocks the complete DSR universe rather than silently reducing the multiple-testing count. The ledger is event-sourced: later `COMPLETED`, `FAILED` or `ABANDONED` events are appended; existing registration events are never edited or deleted. The promotion gate binds every fold to the exact registry SHA-256.


The ledger parser verifies the current file's exact expected trial universe and event order. Append-only history itself must also be verified against Git commit history and reviewed diffs; the parser cannot detect a malicious rewrite that removes prior status events while retaining all initial registrations.


## Point-in-time universe gate integrated with global DSR and append-only trial registry

The public-data runner verifies the structured point-in-time evidence manifest before the first Bitstamp market-metadata or OHLC request. It uses the verifier's per-market eligible start timestamps for retrieval, rather than blindly requesting one common start for every pair. The run summary binds the global 14-trial DSR result to the accepted evidence digest and date-policy mode. This gate runs before the global DSR universe and append-only registry from PR #249.

The manifest is intentionally NOT VERIFIED: exact historic market-order enable timestamps, continuous status ledgers, source snapshot digests, affirmative data-rights acceptance, independent-review attestations and an approved date policy are still missing. The accepted digest is deliberately unpinned. Therefore all requests remain blocked before network access. A future per-market inception choice requires a versioned review of row counts, OOS fold windows, embargoes and untouched holdout before any promotion.


## Global DSR calendar alignment

Global DSR treats every market × strategy series in each fold as one cross-market trial universe. Matching fold numbers alone is insufficient when assets have different listing/inception dates. Before DSR runs, the runner now compares each market's exact UTC OOS start, OOS end-exclusive and next-open liquidation timestamp for all five folds. If any market differs or required timestamps are malformed/missing, every market's promotion screen is blocked as `BLOCKED_STATISTICAL_EVIDENCE_INCOMPLETE`. The final holdout remains untouched. A per-market-inception schedule will therefore need a versioned calendar-alignment design before it can pass this gate; equal timestamps are required, not just equal fold IDs or sample counts.


## Cost and participation sensitivity (diagnostic only)

Every OOS strategy fold replays the same signal sequence across a frozen 20-case grid: cost multipliers `1x, 1.5x, 2x, 3x, 5x` applied equally to per-side fee, half-spread and slippage, crossed with prior-hour-volume participation caps `1%, 2.5%, 5%, 10%`. The primary promotion gate remains the preregistered 1x and 2x cases at 5% participation; the wider matrix is a fragility diagnostic only.

## Additive market-impact sensitivity (uncalibrated)

A separate 20-case grid adds per-side impact surcharges of `0, 5, 10, 20, 40 bps` across `1%, 2.5%, 5%, 10%` prior-hour-volume participation. This is an additive surcharge, not a calibrated square-root impact model or a claim about actual fills. It is a diagnostic stress only and cannot be called realistic without venue-specific order-book depth and execution evidence. All matrix constants are included in the cost-model hash.

The 16 bps fee is a public API example, not the user's actual fee tier; spread and slippage remain assumptions. Participation uses previous-hour volume because future volume is unknown at the decision point. The sensitivity matrix does not replace a calibrated fill model or enable trading.


## Automated Git-history append-only enforcement

The trial-registry parser validates current-ledger schema, the 14 preregistered trials and event order. CI now adds a base-to-head byte-prefix check: `experiment_registry.jsonl` must preserve the exact previous file bytes and may only add complete LF-delimited JSON events at the end. The check uses the PR base SHA on pull requests and the previous commit SHA on pushes, then passes the current full ledger through the existing semantic parser. Rewrites, deletions, reordering, partial events, CRLF changes and invalid appended entries fail offline CI. No provider requests are made.


## Versioned per-market inception / common UTC OOS calendar

The approved `PER_MARKET_INCEPTION_GLOBAL_UTC_OOS_V1` amendment is documented in `PER_MARKET_INCEPTION_GLOBAL_UTC_OOS_V1.md`. The common calendar planner retains each market's own verified inception history for expanding training and indicator warmup, then maps identical UTC OOS folds, next-open liquidation bars and the untouched final holdout into each market's own candle indices. The user's date-policy approval does not waive any rights, historical status, source-hash or independent-review gate.


### Pinned append-only trial-ledger genesis

The original 14 V2_5FOLD registrations are preserved in `experiment_registry.genesis.jsonl`. Its exact Git blob SHA-1 is `10dbeb52941c08cda1f7b1d724b543b41dd6fdc2` and its collision-resistant SHA-256 is `d461f624d8b4af01ec262952574d0e62457154e89614eb3364b3444a52d7ce1d`. Offline CI verifies both commitments, requires the PR base and head ledgers to preserve the exact genesis byte prefix, and then requires the head to preserve the complete base prefix. The original working ledger remains unchanged.


## Historical market-status evidence research — 2026-11-29

`BITSTAMP_HISTORICAL_STATUS_EVIDENCE_RESEARCH_2026-11-29.md` records the official API's current order-entry/matching semantics, the authenticated public-order-event gap-recovery endpoint, and the partial SHIB/SOL listing timestamps. The manifest now records SHIB post-only (07:00 UTC) and limit-only matching (11:00 UTC) on 2022-06-07, and SOL post-only (07:00 UTC) and limit-only matching (11:00 UTC) on 2022-08-23. Full market-order enablement and continuous historical status remain unverified; no provider request was made.


## Public API data-rights terms research — 2026-11-29

`BITSTAMP_PUBLIC_API_DATA_RIGHTS_TERMS_RESEARCH_2026-11-29.md` records the official API commercial-use licence statement and the Bitstamp Ltd Terms of Use. Neither source expressly resolves personal noncommercial retention of raw public API candles or derived research artifacts. `data_rights.status` therefore remains `NOT_VERIFIED`; no API request or data download is authorized.


## Point-in-time evidence captures and data-rights gate

Official-page research extracts are stored under `evidence/source_captures/`. They are small structured excerpts, not full page copies or raw market data. The manifest binds each capture to a relative path and SHA-256. The offline verifier rejects missing/tampered files, path traversal, symbolic links and captures larger than 64 KiB. This proves the committed evidence-extract bytes match the manifest; it does not authenticate the original website or replace independent review. Reviewers must follow the official URLs and validate the claims against the original pages.

The official Bitstamp API documentation describes a commercial Data License Agreement for companies using exchange data commercially. The Bitstamp Ltd Terms separately define Site Materials and restrict copying/scraping/collection, but do not expressly resolve private retention of public API OHLC or derived research outputs. The applicable contracting entity is not established. Therefore `data_rights.status` remains `NOT_VERIFIED`, and no public market-data request or durable market-data storage is permitted by this candidate until written clarification is obtained and independently reviewed. No legal permission is inferred from the commercial-use clause.


## Exchange-wide status incident evidence

The official Bitstamp Statuspage API's returned 50-record incident window includes several explicit all-market trading halts and a platform-wide no-matching period. A normalized extract is stored at `evidence/source_captures/bitstamp_statuspage_market_incidents.json` and hash-bound in the point-in-time manifest. It also distinguishes spot-unaffected derivative incidents and non-trading events. This evidence confirms particular interruptions only; it is not an exhaustive archive or a per-pair continuous market-order ledger. It must not be used to infer trading availability during unreported hours.


## Versioned market-order availability mask (isolated V1 capability)

The separate V1 helper can map a complete, contiguous, source-referenced SPOT order-state timeline onto exact one-hour candle opens. A simulated fill is permitted only when trading, matching and instant/market orders are all explicitly Enabled at that open. The optional backtest mask blocks buys and sells at disabled/no-matching/post-only opens while keeping existing inventory marked and open until an eligible open.

This capability is intentionally not wired into the frozen V2 runner or its promotion gate. V2 still requires the current accepted point-in-time gate and its uninterrupted-enabled status model; no V2 data request has been authorized or made. A new preregistration and evidence-verifier amendment must first define how full timelines with both Enabled and Disabled intervals are accepted. The mask module validates structure and coverage; it does not authenticate the status source or independently verify that source IDs refer to reviewer-approved evidence.

Exact PR #258 head CI run #346 passed 144 tests on Python 3.11 and 144 tests on Python 3.13. The public-research job was skipped. This is offline engineering evidence, not market data, strategy-performance, PAPER-readiness or profitability evidence.


### Exact documentation-head CI confirmation — 29 November 2026

The latest PR #258 head after the README and historical-evidence note were updated is c8ec54f3f5c93335bf6374db9a967965c4f16c01. PR #258 PR-synchronization run #349 (https://github.com/ruthlessjoey/btcidr-trading-lab/actions/runs/46196567794) passed append-only registry verification and all offline test discovery: 144/144 on Python 3.11 and 144/144 on Python 3.13. The public-research job remained skipped. PR #258 remains open/draft/unmerged.


## Future-version full market-order status timeline verifier V1

A separate offline verifier, market_order_status_evidence.py, now defines a fail-closed evidence contract for a future research version whose historical status timelines contain both Enabled and Disabled intervals. It checks the frozen seven-market universe and pair identity; per-market first listing, matching and first market-order enable times; hourly eligible-start calculation; contiguous interval coverage through the frozen end; explicit SPOT trading/matching/instant-market-order state; official evidence type and host; bounded local source-capture files with SHA-256 and capture identity; approved personal noncommercial rights; and two distinct reviewers attesting to the same digest and each required review dimension.

The expected digest is deliberately unset (EXPECTED_STATUS_TIMELINE_SHA256 = None) and no actual status-timeline manifest is committed. The module therefore fails closed by default. Its tests use synthetic fixtures only. The finite Statuspage incident extract remains insufficient to populate any real per-market continuous timeline. This verifier is not wired into frozen V2, does not approve existing status evidence, and does not enable data retrieval or trading.

The market-order mask now labels its output as a structurally built mask, not a verified evidence result; it explicitly reports that source authentication is not performed by the mask module. The separate timeline verifier must succeed first. Exact PR #258 head CI run #378 passed 162/162 offline tests on Python 3.11 and 162/162 on Python 3.13; append-only ledger check passed; public-research job was skipped.


## Full walk-forward and sensitivity propagation for caller-supplied status masks

The optional `execution_allowed_at_open` mask is now propagated through every per-fold execution path: strategy base costs, 2x costs, same-cost buy-and-hold, the 20-case fee/spread/slippage × participation grid, and the 20-case additive impact × participation grid. Each result reports whether a mask was applied and the number of blocked execution opens. The overall research output records a SHA-256 of the mask values and the explicit status `CALLER_SUPPLIED_MASK_APPLIED_SOURCE_AUTHENTICATION_EXTERNAL`.

Supplying this mask intentionally blocks the existing V2 promotion screen with `BLOCKED_STATISTICAL_EVIDENCE_INCOMPLETE`. The current promotion contract does not authenticate or bind the new status timeline evidence, so mask-aware metrics cannot be promoted by V2. Without a mask, the frozen V2 path and output label are unchanged. This optional path remains a future-version research utility and does not enable public data requests, PAPER execution or LIVE trading.

Exact PR #258 head run #387 passed 165/165 tests on Python 3.11 and 165/165 on Python 3.13. Append-only trial-registry verification passed; public research job skipped.


## Two-sided status-timeline coverage and strict date/schema validation

The mask builder now accepts a contiguous full-market status timeline that starts before, and ends after, a shorter candle evaluation slice, but rejects any timeline that begins after the first candle open or ends before the final candle close. It still requires every interval to be contiguous and explicit. This permits safe reuse of one independently verified full-history timeline for fold-level subsets.

The future status-evidence verifier now validates that publication-date strings are real calendar dates, not merely ISO-shaped text, and requires the capture schema version to be an actual integer (JSON `true` is not accepted as version `1`). Exact current PR #258 head CI run #400 passed 169/169 tests on both Python 3.11 and Python 3.13; registry integrity passed and public-research was skipped.


## Exact market identity bound into the availability mask and evaluator (29 November 2026)

The availability-mask builder now requires `market_symbol`, exact `pair`, and the accepted `status_timeline_sha256`. Every supplied status interval must carry the same symbol/pair; ETH intervals cannot be applied to BTC candles. The future status verifier adds symbol/pair to every normalized interval so the verifier-to-mask boundary preserves identity.

The per-market research runner no longer accepts a bare boolean list as the optional mask input. It requires the structured mask result and verifies the exact schema, market symbol/pair against the dataset, status digest format, evidence-source ID list, candle count, full coverage start/end, exact boolean array and blocked-open index before simulation. It returns the status-timeline digest and mask market identity with the result. The mask builder still does not authenticate evidence, and any mask-supplied V2 evaluation remains promotion-blocked.

Exact PR #258 run #435 passed 176/176 tests on Python 3.11 and 176/176 on Python 3.13; append-only ledger verification passed; public-research job skipped.


## Cryptographic independent-review attestations (29 November 2026)

The future V1 status evidence verifier no longer treats reviewer IDs and Boolean fields inside the timeline manifest as proof of independent review. Each reviewer must provide a detached Ed25519 signature over a domain-separated canonical message binding the reviewer ID, exact evidence SHA-256, ACCEPTED status and all five required review attestations. The verifier checks signatures with OpenSSL `pkeyutl`, requires distinct trusted reviewer IDs and distinct Ed25519 public-key fingerprints, and reports each verified fingerprint.

Trusted public keys are supplied separately through `TRUSTED_REVIEWERS_V1.json`, not by the timeline manifest. The registry itself must be canonical JSON and match `EXPECTED_REVIEWER_REGISTRY_SHA256`, a verifier-controlled constant. The public verifier no longer accepts a caller-supplied expected registry digest. That constant remains `None`, and no trusted reviewer registry or real reviewer keys are committed; production loading therefore fails closed. Synthetic tests generate throwaway Ed25519 keys and temporarily patch the pin only within the test process.

The trust root is not yet operational: reviewer identities and keys still require out-of-band verification and explicit approval before a registry is committed and its SHA-256 pinned. OpenSSL is required for verification. Exact PR #258 run #453 passed 182/182 offline tests on Python 3.11 and 182/182 on Python 3.13; registry append-only check passed; public-research job skipped.


## Statuspage history is a bounded recent-incident feed, not a full historical ledger

A separate research note records the historical-coverage limit. The previously captured Bitstamp Statuspage response contained 50 incident objects and spanned 2024-03-02 through 2026-11-04. Atlassian's official generic Statuspage API documentation describes `incidents.json` as returning the 50 most recent incidents; it is contextual documentation, not a Bitstamp-specific contractual statement. The observed Bitstamp response is consistent with this limit but does not prove that the exchange has no other historical export. The frozen window starts 2024-01-01, so the observed feed misses the first two months and cannot prove that intervening status events are complete. Missing incidents must never be interpreted as uninterrupted market availability.

See `BITSTAMP_STATUSPAGE_HISTORY_COVERAGE_RESEARCH_2026-11-29.md`. All seven pair-specific status ledgers remain INCOMPLETE / NOT VERIFIED.


### Exact-head verifier and Statuspage coverage confirmation — 29 November 2026

Current PR #258 head `719d7d970ec516c4ee139509e580369d519308b5` passed run #469 (https://github.com/ruthlessjoey/btcidr-trading-lab/actions/runs/46206272087): 185/185 offline tests on Python 3.11 and 185/185 on Python 3.13; append-only ledger check passed; public-research job skipped. The test suite now covers the production loader failing closed when the separately pinned reviewer trust-root digest is unset, as well as OpenSSL absence and noncanonical reviewer-registry bytes.


## New official Bitstamp historical market-state API research

A separate API research note inspects the official GET /api/v2/markets/ and POST /api/v2/order_data/ contracts. /markets/ documents current trading and instant/market-order state fields, not historical transitions. /order_data/ documents historical public order events for WebSocket gap recovery via since_id/until_id, but the API docs do not establish retention, full-history coverage or any market-status transition events. Order events and absence of order events cannot prove venue availability. No endpoints were called. See BITSTAMP_HISTORICAL_MARKET_STATE_API_RESEARCH_2026-11-29.md.


## Exact-head CI — pinned trust anchors and runner input hardening (29 November 2026)

PR #258 current head `0041b2daad8f2ac8033ede9cfe90e851be469cbf` passed exact-head run #491 (https://github.com/ruthlessjoey/btcidr-trading-lab/actions/runs/46207009089): 193/193 offline tests on Python 3.11 and 193/193 on Python 3.13; append-only trial-ledger verification passed; public-research job skipped.

Both evidence acceptance pins are now verifier-controlled: EXPECTED_STATUS_TIMELINE_SHA256 and EXPECTED_REVIEWER_REGISTRY_SHA256. The public verifier accepts neither as a caller argument. The production loader rejects if either pin is unset. Canonical Base64 is required for trusted Ed25519 public keys and reviewer signatures. Synthetic tests patch the constants only in-process.

The per-market runner now rejects whitespace-only mask source IDs, Boolean/invalid coverage timestamps, Boolean interval counts, and Boolean or malformed blocked-open timestamp lists. These are additional checks at the structured mask boundary; the mask still does not authenticate the source itself and masked V2 promotion remains blocked.


## Bitstamp 2026-11-09 API status semantics change — mandatory historical versioning

Bitstamp's official changelog says the markets endpoint now exposes `matching`, and `trading` now reports order entry rather than the older combined trading state. During a no-matching halt, current semantics are `trading=Enabled`, `matching=Disabled`, while instant/market orders are rejected. Under the older behavior, `trading=Disabled` could mean no matching or full trade halt. The frozen research window ends 2026-11-01, so all historical intervals are legacy and require separate independent evidence for order-entry, matching and instant/market-order states. See `BITSTAMP_MARKET_STATE_SEMANTICS_CHANGE_2026-11-09.md`.

The future V1 verifier, mask and runner now preserve `status_semantics_version`; the reviewers sign `reviewed_status_semantics`. The entire 9 November UTC date is deliberately treated as ambiguous because the official changelog supplies a date but no exact effective time. Legacy intervals must end by 2026-11-09T00:00Z; post-change intervals may begin only at 2026-11-10T00:00Z. No status transition is inferred from one legacy `trading` field.

Exact PR #258 run #517 passed 206/206 offline tests on Python 3.11 and 206/206 on Python 3.13; append-only ledger passed; public research skipped.
