# Market-order availability mask — V1 design

## Purpose

A historical OHLC backtest must not assume that a market-order fill was possible at every candle open. Exchange-wide trading halts, no-matching states, and post-only periods must suppress simulated market-order fills while positions remain open until trading is again executable.

## Contract

- Input candles form an exact contiguous UTC one-hour schedule with explicit open and close boundaries.
- Input status intervals must cover the entire candle window with no gaps or overlaps. The verified timeline may extend beyond the candle slice being evaluated, but it may never end before the last candle close.
- Each interval must be explicitly classified as SPOT, with source evidence IDs and all three order-state values: trading, matching, and instant/market orders.
- An open is executable only when all three states are Enabled at the exact open timestamp.
- Disabled, no-matching, or post-only periods block fills. Unknown states, missing intervals, non-SPOT intervals, or missing source references fail closed.
- The simulator may preserve an existing position and its marked equity during a halt, but it cannot create a buy or sell fill until a later executable open. The latest strategy target is retried at the next eligible open.

## Implementation status

- market_order_availability.py implements the offline, full-coverage state-to-candle-open mask.
- research_runner.backtest and _backtest_walk_forward_fold accept an optional exact-boolean mask. When supplied, no fills occur at blocked candle opens; the position remains open and the target is retried at the next eligible open.
- The optional mask is not wired into the frozen V2 runner. The current V2 evidence schema only accepts uninterrupted Enabled intervals; any reported outage therefore keeps that evidence gate blocked. A new, reviewed preregistration amendment must define how verified disabled intervals and candle coverage enter the research design before using the mask for V2/V3 results.
- This module does not authenticate status evidence. Callers must only supply intervals returned by a separately accepted, hash-pinned, independently reviewed verifier. The current finite Statuspage extract is not sufficient to construct a complete timeline.
- No network, provider, account, order or execution access is performed. No data is fetched. This is offline research/simulation code only.

## Explicit limitations

The mask uses exact candle-open state because the simulator fills only at next candle open. It does not model intrabar order availability changes, partial matching through a halt, order queue priority, or the actual order book. It does not convert OHLC prices into evidence of market availability. Those remain separate execution-model constraints.


The mask result is deliberately labelled MARKET_ORDER_AVAILABILITY_MASK_BUILT_V1, not VERIFIED. It exposes the referenced source IDs but does not authenticate them. Evidence acceptance and digest verification must be completed by the separate market_order_status_evidence verifier before the mask is treated as usable research input.


## Full evaluation propagation and promotion boundary

The optional mask is now propagated unchanged through base-cost and 2x-cost OOS simulations, buy-and-hold benchmarks, all 20 cost/participation sensitivity cases, and all 20 impact/participation sensitivity cases. Result summaries expose the mask-applied flag and the number of blocked execution opens; the top-level evaluation includes a SHA-256 of the Boolean mask values. This makes it auditable that no sensitivity replay silently reverted to the legacy always-executable assumption.

When a mask is supplied, the current V2 promotion screen is forced to `BLOCKED_STATISTICAL_EVIDENCE_INCOMPLETE`, and the walk-forward status says promotion is blocked. This is intentional: V2 does not yet bind an accepted status-evidence digest or reviewer attestation into its promotion contract. A future version must update the promotion-evidence schema and independent review before any masked result can be promoted. The no-mask V2 code path retains its previous behavior.


The status timeline may start before the first candle open and end after the last candle close, provided its intervals are contiguous and it fully covers the entire evaluated candle slice. A timeline that starts after the first candle open or ends before the final candle close is rejected. This permits reusing an independently verified full-market timeline for shorter fold or report windows without trimming away context.


## Two-sided timeline coverage

A status timeline may begin before the first candle in a requested slice and may extend beyond its final close. It must nevertheless be contiguous across all supplied intervals, cover the first candle open and the last candle close, and cannot start late or end early. This allows one full verified market timeline to drive multiple fold-level mask slices without discarding earlier or later status context.

The exact-head CI run #400 validated both preceding and following timeline coverage as well as the blocked-open mapping.


## Market identity and evidence digest binding

The mask builder requires the exact frozen `market_symbol`, `pair`, and the accepted status-timeline SHA-256 supplied by the separate verifier. Every status interval must itself carry the same symbol and pair. A cross-market interval list is rejected even if its timestamps and states are structurally valid.

The returned mask includes `market_symbol`, `pair`, and `status_timeline_sha256`; it continues to identify itself as a built mask and states that it does not authenticate evidence. Per-market evaluation consumes the structured mask, not a bare boolean list, and independently compares the symbol/pair and coverage window against its dataset before forwarding the exact booleans to the simulator. V2 promotion remains blocked for every masked result.


## Additional strict validation at the runner boundary

The per-market runner independently rejects whitespace-only source IDs, invalid or Boolean coverage timestamps, invalid/Boolean status interval counts, and malformed/Boolean blocked-open timestamps. It checks the blocked-open list against exact candle open timestamps before passing the availability mask to the walk-forward simulator. These checks do not authenticate status evidence; source authentication remains external to the mask builder and any mask-supplied V2 promotion remains blocked.


## Status semantics version and source lineage

Each interval must carry a versioned Bitstamp API state-semantics identifier and an official changelog source ID. Legacy pre-2026-11-09 intervals are allowed only with separate explicit source IDs for order entry, matching and instant/market-order availability. The mask includes all generic, semantics and field-specific legacy source IDs in `status_evidence_source_ids`, preserves interval semantics, and exposes `status_semantics_versions`. The entire 2026-11-09 UTC day is blocked because the official documentation does not publish an exact effective time.
