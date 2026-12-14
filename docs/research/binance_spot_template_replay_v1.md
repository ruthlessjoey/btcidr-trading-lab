# Bounded Binance Spot strategy-template replay

Status: exploratory gross-only run; not an OOS acceptance test and not PAPER-eligible.

## Data flow

1. Screen the current Binance Spot universe using the existing bounded metadata scanner.
2. Select up to 50 highest-quote-volume screen-pass symbols.
3. Fetch up to 1,000 closed candles per symbol for a fixed interval (5m, 15m, 1h, 4h, or 1d) from unauthenticated public REST `GET /api/v3/klines` on `data-api.binance.vision`.
4. Exclude the currently forming candle using Binance server time.
5. Reject malformed histories, missing candle intervals, and histories with fewer than 21 closed candles. No gap filling.
6. Run all six frozen strategy templates with the conservative OHLCV simulator.
7. Print aggregate counts and per-strategy gross-only metrics. No raw candles, symbols, or per-market trades are persisted or printed.

## Fixed replay assumptions

- The CI exploratory replay uses 4-hour candles; the runner also supports 5-minute, 15-minute, 1-hour and daily candles.
- Stop-loss: 100 bps (1%).
- Take-profit: 200 bps (2%).
- Maximum holding: 10 bars.
- Cooldown: 1 bar.
- Costs: zero-cost gross-only calculation. The reported break-even all-in round-trip cost equals gross expectancy; it is not a claim that actual costs are zero or that a strategy is profitable after costs.

These are transparent research parameters, not tuned or validated settings.

## Interpretation limits

- The universe is the current active Binance Spot list. Delisted and historically inactive symbols are absent, creating survivorship bias.
- The 50-market cap selects from the current quote-volume-ranked shortlist. It is not a point-in-time historical universe.
- Results are exploratory gross performance, not a walk-forward acceptance result. The 70% minimum OOS win rate, four-regime requirement, multiple-testing correction, and minimum 240 OOS trades are not evaluated by this runner.
- Current public REST candles are subject to the applicable Binance API Market Data Terms and Binance Terms of Use. This runner uses the public REST API, not the separate `data.binance.vision` historical archive.
- The runner performs no fitting, threshold search, persistence, wallet access, or order placement.

## Output invariants

The JSON output contains only aggregate counts, per-strategy gross metrics, a dataset digest, and explicit status flags. It always reports:
- `walk_forward_status=NOT_RUN`
- `point_in_time_universe_status=NOT_ESTABLISHED_CURRENT_SURVIVORS_ONLY`
- `net_profitability_established=false`
- `seventy_percent_oos_win_rate_established=false`
- `paper_eligible=false`
- `execution_authorized=false`

LIVE remains disabled.
