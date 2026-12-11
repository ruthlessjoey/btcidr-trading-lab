# Deterministic Research Feature Calculation Contract — 11 December 2026

## Purpose

This contract defines reproducible feature calculations over already-normalized \`markets.candles.Candle\` values. It is an offline research primitive. It does not fetch market data, infer missing candles, create strategy thresholds, generate orders, or authorize PAPER/LIVE execution.

## Catalog

| Feature ID | Unit | History | Calculation |
|---|---|---:|---|
| \`close_return_bps_1\` | bps | 2 candles | \`(latest_close / previous_close - 1) × 10,000\` |
| \`sma_gap_bps_20\` | bps | 20 candles | \`(latest_close / mean(latest_20_closes) - 1) × 10,000\` |
| \`volume_ratio_bps_20\` | ratio_bps | 21 candles | \`latest_volume / mean(previous_20_volumes) × 10,000\` |
| \`atr_bps_14\` | bps | 15 candles | Mean of 14 true ranges divided by latest close, × 10,000 |
| \`realized_volatility_bps_20\` | bps | 21 candles | Population standard deviation of 20 natural-log close returns, × 10,000 |
| \`candle_body_bps_1\` | bps | 1 candle | \`(close - open) / open × 10,000\` |
| \`close_location_bps_1\` | bps | 1 candle | \`(close - low) / (high - low) × 10,000\` |

\`ratio_bps\` is a scaled ratio, not a return. A value of 10,000 represents 1.0× the prior-volume baseline.

## Input and determinism rules

- Inputs must be validated \`Candle\` instances from the canonical candle schema.
- The input sequence must be a tuple or list and timestamps in each used trailing window must be strictly increasing at a constant interval.
- The module uses only the required trailing window for each feature. Earlier supplied candles do not affect the result.
- Missing volume is not converted to zero. Volume ratio fails closed if any required volume is absent or the prior-volume mean is zero.
- Zero-range candles have undefined close-location and are rejected.
- Unsupported feature IDs, insufficient history, duplicate requested IDs, and malformed inputs are rejected; no value is imputed.
- Decimal arithmetic is used for calculations. Realized volatility uses Decimal natural logarithm and square root at a fixed precision of 40 digits.
- Units and window sizes are fixed by feature ID. No strategy thresholds or signal decisions are embedded in this catalog.

## Scope and limitations

This module calculates features only. It does not establish candle completeness, market identity, source rights, point-in-time provenance, listing survival bias, or data admission. Those remain separate gates. It does not bind feature IDs to strategy rules; that integration must validate each rule's feature ID and unit against this catalog. It does not compute entry/exit/invalidation decisions.

All outputs remain research-only. This module adds no PAPER eligibility or execution authority. Profitability remains NOT ESTABLISHED.


## Pure typed rule evaluation

The research layer also includes a pure evaluator for canonical, SHA-256-pinned rule-plan JSON. It accepts the compiled-plan object contract from the typed rule compiler without importing the compiler module, rechecks its schema and false execution/PAPER flags, and validates the rule-plan digest, preregistered parameter digest, canonical JSON representation, supported strategy, exact entry/exit/invalidation groups, supported feature IDs, feature units, parameter identifiers and comparison operators. It then compares the supplied FeatureValue objects and returns only three booleans plus condition-level results.

Every calculated feature value carries the basis candle open time and SHA-256 of that canonical candle. The evaluator requires every feature in a plan to share the same exact basis candle, preventing mixed-time feature snapshots. The evaluator does not create BUY/SELL decisions, orders, positions, state or execution authority. It requires feature inputs to match the exact referenced feature set and rejects duplicate, missing, extra, malformed or wrong-unit feature values. The upstream compiler remains responsible for verifying frozen parameter bytes; this evaluator's hash checks do not authenticate who authored the plan or the provenance of market data.
