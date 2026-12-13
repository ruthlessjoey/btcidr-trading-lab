# TMM profitability probation and evidence gate V1

Status: research acceptance policy only. No bot execution, capital allocation, exchange connectivity, or PAPER/LIVE authority.

## Starting universe

The repository's current pinned research configuration contains one market: Binance Vision BTCUSDT, daily candles, read-only. The research engine currently recognizes six strategy families:

- launch_stabilization
- volume_ignition
- breakout_retest
- trend_continuation
- volatility_expansion
- pullback_continuation

Therefore the evidence-first starting experiment is **1 market × 6 strategy arms = 6 research arms**. These are hypotheses under test, not six running bots. Expansion to additional spot markets requires an independently verified spot-instrument allowlist, point-in-time dataset rights, delisting/failed-token coverage, and fresh walk-forward evidence. No arbitrary 1,000-agent fleet is created: more agents do not create statistical edge and increase multiple-testing and operational risk.

## Graduation gate

Every arm must independently pass the existing `markets.research.walk_forward.evaluate_walk_forward` evaluator using the V1 policy in `probation_policy.py`:

| Gate | Requirement |
|---|---:|
| Out-of-sample folds | At least 4 |
| Regimes represented | Trend, range, high volatility, low volatility |
| OOS trades per fold | At least 60 |
| Total OOS trades | At least 240 |
| Net win rate | At least 70% in every fold |
| Net expectancy | At least +5 bps per trade in every fold |
| Profit factor | At least 1.50 in every fold |
| Maximum serial-trade drawdown | At most 10% per fold |
| Worst net trade | No worse than -200 bps per fold |
| Family-wise significance | Exact sign test, Bonferroni-adjusted alpha 0.01 |

All costs are deducted before win-rate and expectancy calculations. The evaluator already binds the registered round-trip cost-model digest, requires hypothesis/parameter/dataset digests and a source-rights evidence identifier, checks chronology/embargo, rejects overlapping trades, and requires every fold and regime to pass. The sign-test assumptions and limitations remain those in the walk-forward contract; statistical significance is not a future-profit guarantee.

The caller must set `hypotheses_tested` to the complete number of arms tested in the preregistered family. For the initial six-arm universe this is six, not one. If more markets are added, the count must expand accordingly. No arm may be promoted by hiding failed variants or repeatedly tuning against the same holdout.

## Risk policy during any later PAPER integration

- Spot-only, long-only; no leverage, margin, shorts, or derivatives.
- The existing M6 evaluator remains the only risk authority.
- No strategy arm is PAPER-eligible merely because it passes this research gate.
- TradingView V1 stop/target template uses a 1.5 ATR stop and 2R target as test parameters, not as validated optimal settings.
- A later portfolio risk policy must independently cap per-trade risk, total exposure, daily loss, drawdown, stale signals, liquidity, and correlated exposure; all caps fail closed.
- No live wallet keys, custody, deposits, withdrawals, or order routing are part of this work.

## $10 → $250/day target arithmetic

A $250 net daily profit on $10 starting equity requires a 25× daily profit relative to starting capital: 2,500% net return in one day, ending equity $260 before any subsequent compounding. The 70% win-rate gate does not imply that return. It is a separate research filter and can pass while dollar profit remains tiny or negative after sizing and costs.

No backtest can be described as achieving the dollar target unless a reproducible, point-in-time, out-of-sample portfolio simulation demonstrates the exact net dollar result after fees, spread, slippage, impact, rejected fills, and liquidity constraints. The current repository's BTCUSDT daily research configuration is not evidence of $250/day. The target remains UNPROVEN.

## Data admission blocker

The current config pins only BTCUSDT daily candles. It is not a multi-market memecoin dataset and does not contain enough admitted evidence to run the four-regime, 240-trade graduation test for all six arms. The research policy is ready; the empirical result is not. No synthetic fixtures may be represented as market performance.
