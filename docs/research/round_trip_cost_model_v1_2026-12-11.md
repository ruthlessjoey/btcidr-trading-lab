# Round-trip cost aggregation model v1

## Purpose

This module makes the existing `round_trip_costs_v1` identifier resolve to one deterministic, versioned calculation. It removes the possibility that the walk-forward evaluator silently accepts an arbitrary cost-model ID while applying an unversioned local sum.

## Defined semantics

For each completed trade, callers supply four explicit round-trip cost components, all denominated in basis points:

- fee cost
- spread cost
- slippage cost
- market-impact cost

The model validates that each value is a finite Decimal and nonnegative, then calculates:

`total_cost_bps = fee_cost_bps + spread_cost_bps + slippage_cost_bps + market_impact_cost_bps`

`net_return_bps = gross_return_bps - total_cost_bps`

Net return must remain greater than -10,000 bps. The model has a canonical specification JSON and SHA-256 digest. The digest is a required, explicit field in each preregistered strategy hypothesis and walk-forward evidence record; it has no implicit default. The binding layer compares both model ID and digest. The walk-forward result records both the supported model ID and exact model digest. The canonical specification pins Decimal precision at 256 digits, limits each input to 64 significant digits and exponent magnitude 64, and performs aggregation in a local Decimal context so caller precision cannot silently change the result.

## Explicit limitations

This is an aggregation model, not a market-cost estimator. It does not estimate or independently verify venue fee schedules, entry/exit spread, slippage, market impact, liquidity, order size, or the provenance of supplied component values. The four supplied components must already represent total round-trip costs for the trade. No default fee, spread, slippage, or impact values are supplied.

The model does not prove net profitability. Real-data OOS evaluation remains blocked until the underlying cost inputs and their sources are independently evidenced and the dataset has admissible rights/provenance.

## Safety

Offline research only. No data fetching, exchange access, orders, positions, PAPER authorization, or LIVE authorization. No protected paths or Workstream B artifacts are touched.
