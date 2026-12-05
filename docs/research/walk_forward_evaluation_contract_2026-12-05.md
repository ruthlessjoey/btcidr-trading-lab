# Walk-forward research evaluation contract

Date: 5 December 2026

## Purpose and status

This is an offline evaluator for supplied, completed long-only spot trade records. It is not a signal generator, market-data parser, parameter optimizer, portfolio simulator, or execution component. It does not download, persist, or redistribute market data. The existing six strategy identifiers are accepted as labels only; no strategy in this module creates entries or exits.

A passing result means only that the supplied records satisfy the caller's explicit research thresholds. It does not demonstrate future profitability, establish a deployable edge, make any strategy PAPER-eligible, or authorize orders. paper_eligible and execution_authorized remain false.

## Evidence inputs

Each evaluation requires:

- an allowlisted strategy identifier;
- SHA-256-shaped references for the preregistered hypothesis, fixed parameters, and dataset;
- a non-empty source-rights evidence identifier;
- at least one chronological fold with training interval, embargo, out-of-sample interval, a caller-supplied market-regime label, and completed out-of-sample trades;
- each trade's entry/exit timestamps, gross return in basis points, and separate fee, spread, slippage, and market-impact costs.

The digests and rights identifier are evidence references only. This module does not read dataset bytes, recompute the hashes, authenticate signatures, prove that a strategy was preregistered, or validate a provider licence. Those checks must be performed by a separately reviewed data-ingestion and evidence-governance process before supplying records.

Each evidence package identifies the preregistered hypothesis family by SHA-256 and the total number of hypotheses tested in that family. The evaluator itself computes the fixed `exact_binomial_sign_v1` one-sided exact binomial sign-test p-value from the validated net OOS trade returns; callers cannot supply a p-value or choose a test identifier. The evaluator applies a Bonferroni family-wise correction: adjusted p = min(1, computed p × hypotheses tested). The configured family-wise alpha is explicit. The exact sign test assumes independent, identically distributed nonzero trade signs, excludes zero-return ties, and does not correct serial dependence or test mean expectancy/payoff magnitude. The family count and completeness still require independent preregistration and audit evidence.

The policy also enforces a minimum total out-of-sample trade count across all folds, in addition to each fold's minimum. A large total cannot compensate for a failed individual fold.

## Chronology and leakage controls

- All timestamps must be timezone-aware and are normalized to UTC.
- The training interval must be positive.
- The training end plus embargo must be strictly earlier than the OOS start.
- Each trade must be wholly contained inside its fold's OOS interval.
- OOS fold intervals must be supplied in chronological order and must not overlap.
- Trades inside a fold must be supplied chronologically and must not overlap. This is a single serial strategy stream; overlapping multi-position portfolios are out of scope because position sizing and concurrent capital allocation are not represented.
- Duplicate fold names, missing regimes, unsupported strategies, malformed hashes, missing rights references, non-finite values, negative costs, and losses at or below -10000 bps are rejected or fail closed.

A regime label is not independently discovered or verified here. Its definition and point-in-time assignment must be recorded by the caller and reviewed separately.

## Cost and metric treatment

For each trade:

net_return_bps = gross_return_bps - fee_cost_bps - spread_cost_bps - slippage_cost_bps - market_impact_cost_bps

The fee field must include the complete entry and exit fee for the trade. All cost inputs must be nonnegative. The evaluator reports gross expectancy, average total cost, net expectancy, net win rate, net profit factor, worst net trade, and the maximum drawdown of the serial per-trade compounded return stream.

That drawdown is not portfolio drawdown. It assumes one serial trade at a time and compounds each trade as a sequential return observation. It must not be interpreted as the result of concurrent positions or any particular notional allocation.

Each fold is gated independently. A strong fold cannot offset a failed fold. The overall research gate fails when the minimum fold count is not met, any required regime is absent, or any fold misses a configured trade-count, win-rate, net-expectancy, drawdown, worst-loss, or optional profit-factor floor. If a configured profit-factor floor cannot be calculated because there are no losing trades, the gate fails closed as undefined rather than treating a small all-winning sample as conclusive.

## Interpretation and next gate

Tests use synthetic records only to verify evaluator mechanics. They are not historical market evidence and must never be reported as strategy performance. Real evaluation remains blocked until a point-in-time dataset is admitted with independently verified rights, retention permission, source provenance, capture timestamps, delisted/failed-token coverage, and reproducible raw-data hashes. The test dataset must then support walk-forward folds with frozen hypotheses and parameters, realistic execution costs, and independently assigned regimes.

No values in this contract establish a high win rate, a 10x return, or an overnight profit target. The system remains spot-only, long-only, PAPER-only; LIVE remains disabled. No integration with the production runner or M6 is included or authorized.
