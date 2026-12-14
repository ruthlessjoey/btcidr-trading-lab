# Preregistered Spot parameter research v1

Status: implementation candidate; research-only; no profitable candidate or PAPER eligibility is established.

## Fixed trial family

The registry is generated deterministically from the six reviewed strategy templates:

- Entry threshold scale: 0.80x, 1.00x, 1.20x.
- Stop/target presets: 75/150, 100/200, 125/250 basis points.
- Maximum holding: 10 bars.
- Cooldown: 1 bar.
- Fixed trial count: 6 x 3 x 3 = **54**.

Only entry-condition numeric thresholds are scaled. Exit and invalidation thresholds remain fixed. Every trial binds canonical parameter bytes, parameter SHA-256, compiled rule-plan SHA-256, and a stable trial identifier into one canonical registry digest. Any change to the grid changes the registry digest and requires a new preregistration.

This is a bounded seed-family search, not 1,000 independent bots. It is not a claim that the candidate family is exhaustive or profitable.

## Chronological data separation

For a single market history, the default partition is:

- First 60%: training only.
- Next 20%: validation only.
- Final 20%: reserved holdout.
- Ten complete candles between each partition are embargoed and excluded from all three slices.

The splitter requires constant, strictly increasing candle intervals and minimum partition sizes. It never fills gaps. Training search accepts only training slices and has no validation or holdout parameter. Validation accepts only a frozen training selection and later validation slices; it rejects a changed trial registry, changed cost assumptions, market-set changes, interval changes, or a violated embargo. No holdout input exists in either function.

## Training selection

All 54 trials are evaluated against only the training slices using explicitly supplied, per-market round-trip fee, spread, slippage, and impact assumptions. Selection requires minimum market coverage and trade counts, positive net expectancy across trades and positive median per-market net expectancy, and net profit factor above 1.0. The ranking is deterministic and selects at most one candidate for untouched validation.

The search stores only aggregate training metrics and a frozen candidate reference. It does not persist raw candles, market-level trades, or symbols. Cost and rights evidence IDs are references only: this code does not authenticate licences, signatures, exchange fee pages, venue spread history, or point-in-time market status.

## Validation and promotion boundary

Validation tests only the frozen candidate. It deducts the exact frozen cost assumptions, computes net win rate, net expectancy, net profit factor, worst net trade, maximum per-market serial-trade drawdown, and a one-sided exact sign test Bonferroni-adjusted by all 54 preregistered trials.

A single validation split is only a preliminary screen. Even if its reported metrics pass, the result explicitly remains **not accepted** until the existing independent walk-forward evaluator receives the required chronological folds and independently sourced regime labels. The existing gate's per-fold trade counts, all four regimes, family-wise significance, cost provenance, and full point-in-time dataset requirements remain mandatory. The final holdout remains reserved for a separately approved once-only test after a candidate survives all prior gates.

No output from this module grants paper_eligible or execution_authorized.

## Current data limitations

The completed 4-hour replay used the current active Binance Spot universe, selected current high-volume markets, and zero-cost gross-only metrics. Its six seed families all produced negative gross expectancy. That replay cannot be reused to tune and then validate candidates. Current-survivor bias, the lack of accepted point-in-time universe evidence, and the absence of venue-calibrated Tokocrypto costs remain blockers for a real candidate search. Do not substitute Binance costs for Tokocrypto costs, and do not treat synthetic test costs as market evidence.

No extra runtime packages, paid services, keys, wallets, exchange trading endpoints, or order-routing components are required.
