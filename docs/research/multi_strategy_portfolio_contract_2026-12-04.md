# Multi-strategy PAPER portfolio sizing — research contract

Date: 4 December 2026

## Scope and non-authority

This is an offline, deterministic sizing proposal contract. It has no provider access, persistence, exchange integration, wallet access, or order submission. Every output sets both `execution_authorized=false` and `paper_eligible=false`. It is not connected to the production runner or M6. A later integration requires separate review and explicit approval; M6 remains the sole risk authority.

The contract is spot-only and long-only by construction: it sizes positive notional proposals and contains no short, leverage, margin, or derivatives fields.

## Research strategy families

The initial strategy identifiers are:

1. `launch_stabilization`
2. `volume_ignition`
3. `breakout_retest`
4. `trend_continuation`
5. `volatility_expansion`
6. `pullback_continuation`

This module does not generate signals or claim that any strategy has an edge. Callers must supply a conservative, independently evaluated expected net edge in basis points and an uncertainty haircut. The allocator computes:

`conservative_net_edge_bps = expected_net_edge_bps - edge_uncertainty_bps`

The supplied expected edge must already be net of estimated fees, spread, slippage and other execution costs. If costs or uncertainty are not supportable from evidence, the candidate should not be proposed. Passing the configured edge floor is a sizing condition, not proof of profitability.

## Portfolio constraints

Each proposal is bounded by the minimum of:
- requested notional;
- per-position maximum;
- candidate-specific liquidity cap;
- remaining total portfolio exposure;
- remaining strategy-family exposure;
- remaining correlation-group exposure.

Additional fail-closed controls:
- maximum number of open positions;
- daily loss stop;
- portfolio drawdown stop;
- duplicate candidate IDs rejected to prevent double-counting;
- unsupported strategy IDs rejected;
- deterministic ordering by conservative net edge, then candidate and strategy identifiers;
- non-finite, negative, missing, or malformed numeric inputs rejected.

The current state and policy are supplied explicitly. This module does not estimate correlation, losses, liquidity or net edge; those inputs must be validated upstream. Correlation groups are conservative caller-defined buckets, not a statistical correlation model.

## Verification and limitations

- Offline standard-library implementation only.
- No real market data or historical backtest is included.
- No parameter optimization or walk-forward validation is included.
- No profitability or win-rate claim is made.
- Portfolio allocations are proposals only and cannot authorize PAPER execution.
- Before any PAPER evaluation, require reproducible multi-regime backtests with point-in-time data rights, fee/slippage/impact modeling, survivorship and delisting controls, out-of-sample and walk-forward validation, and independent M6 risk review.
