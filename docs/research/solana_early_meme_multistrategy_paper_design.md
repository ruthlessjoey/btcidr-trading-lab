# Solana Early Meme-Market Research and Multi-Strategy PAPER Design

Status: proposal only; not enabled in the production PAPER runner.
Scope: TMM repository only. No MEME_INTEL integration.
Safety: spot-only, long-only, PAPER-only. LIVE remains disabled.

## Objective

Research early, asymmetric meme-coin opportunities while preserving capital-protection gates. The objective is to test whether earlier discovery and diversified entry/exit hypotheses improve net, executable PAPER results after fees, spread, slippage, latency, and failed-exit assumptions. Multipliers (2x, 5x, 10x, 100x, 1,000x, 10,000x) are outcome labels for analysis, not forecasts or required trade targets. Extreme outcomes must not be used as expected returns.

## Current verified baseline

The production scanner currently:
- Watches a fixed 14-token mint allowlist.
- Queries DEX Screener, GeckoTerminal 5-minute OHLCV, and public Solana getTokenSupply.
- Restricts pools to Raydium/Orca and canonical SOL/USDC quote mints.
- Requires liquidity >= $250,000, 24h volume >= $500,000, <=5% feed divergence, <=900-second candle age, >=24 completed 5-minute candles, and verified token decimals.
- Selects at most three eligible pools, ranked by liquidity then volume.
- The production strategy is one 5-minute EMA momentum setup with ATR regime filter, multi-candle trend confirmation, volume surge, and stop/take-profit/trailing/reversal exits. Default allocation fraction is 5%, with strategy parameter bounds.
- Latest post-merge run #15 passed end-to-end, but had zero fills and all eligible markets returned HOLD / M6 NO_TRADE.

## Proposed architecture (research first)

### 1. Early-universe discovery layer

Add a separate discovery feed that can find pools/tokens not present in the fixed 14-token list. Do not make any discovered asset tradable merely because it is new.

For every candidate, record a point-in-time snapshot with:
- Chain, token mint, pool address, DEX, base/quote mint, pool creation timestamp and observed-first-seen timestamp.
- Market capitalization only when circulating supply and price are both independently sourced, timestamped, and quality-checked. Otherwise label market cap UNKNOWN. Never substitute FDV for market cap.
- FDV, circulating supply, total supply, liquidity USD, 5m/1h/24h volume, transaction count, unique buyers/sellers, buy/sell volume imbalance, price impact and spread where reliable.
- Liquidity-to-market-cap ratio, volume-to-liquidity ratio, age of pool, age of token where independently established, and price/volume acceleration.
- Holder concentration, top-holder share, creator/deployer share, mint/freeze authority state, metadata mutability, LP lock/burn evidence, and token-program identity when obtainable from public chain data.
- Provider, endpoint, retrieval time, source terms/rights, raw response hash, parser version, and missingness flags.

Unknown, stale, contradictory, or unlicensed fields remain UNKNOWN and cannot pass a safety gate. Never infer a token's safety from social popularity or a symbol match.

### 2. Candidate stages

A. DISCOVERED: new mint/pool observed; no trade eligibility.
B. IDENTITY_VERIFIED: exact mint, pool, DEX, quote mint, decimals and chain identity verified.
C. MARKET_QUALITY: liquidity, executable spread/impact, volume quality and age checks passed.
D. CONTRACT_RISK_REVIEW: available authority, holder concentration, LP and transfer-risk evidence reviewed; unresolved critical risk blocks.
E. SIGNAL_READY: one or more preregistered strategies emit a candidate signal.
F. M6_ELIGIBLE: all existing M6 risk and market gates pass unchanged.
G. PAPER_DECISION: PAPER engine accepts/rejects; no LIVE route exists.

### 3. Strategy research slate

Each strategy must have a unique immutable ID/version, preregistered parameters, separate signals, explicit invalidation/exit rules, and independent walk-forward/OOS evaluation.

- Launch Liquidity Stabilization: wait for liquidity to remain above a threshold for multiple observations; reject immediate launch spikes and disappearing liquidity.
- Early Volume Ignition: detect sustained acceleration in unique buyers, transaction count and buy volume relative to a rolling baseline; filter wash-like repetitive flows.
- Breakout + Retest: require a completed-candle close through a range, then a successful retest with volume confirmation; avoid buying the first wick.
- Trend Continuation: EMA alignment, higher highs/lows, volume confirmation and volatility regime filter.
- Volatility Compression Expansion: detect contraction followed by confirmed expansion; require executable liquidity and spread checks.
- Pullback Continuation: enter only after an established trend's pullback holds a defined structure and recovers.
- Exit overlay: hard risk stop, thesis invalidation, liquidity deterioration, time stop, partial-profit research variants, and trailing exit. Every exit variant is tested net of fees and realistic execution.

No strategy may override token identity, provider rights, point-in-time evidence, M6 risk, or PAPER-only boundaries. No strategy is assumed profitable until independently validated.

### 4. Ensemble and portfolio design

- Strategies produce independent candidate records; a deterministic ranker compares evidence quality, expected net edge, liquidity, freshness and risk.
- Avoid double-counting correlated signals. Require distinct evidence families for high conviction.
- Multiple strategies may observe the same asset, but portfolio allocation must not duplicate exposure accidentally.
- Position count is not the risk budget. Enforce aggregate open-risk, per-token exposure, liquidity participation, correlated-token concentration, daily loss and drawdown limits through existing approved risk controls.
- The scanner may retain a wider research watchlist, but only a small, risk-budgeted subset may reach PAPER allocation.
- Do not increase the current 5% default allocation or relax M6 gates as part of this research proposal. Any later change requires separate evidence and approval.
- If the system cannot estimate executable exit capacity, it must not size a position.

### 5. Validation protocol

- Preserve point-in-time universe membership, including delisted/dead tokens and failed launches to prevent survivorship bias.
- Capture first-seen timestamps and avoid using data unavailable at the decision time.
- Model fees, spread, slippage, price impact, latency, partial fills, failed sells, liquidity withdrawal and adverse selection.
- Use chronological walk-forward folds and a final untouched holdout. Register all strategy trials to control multiple-testing/data-snooping bias.
- Report net return, expectancy, win rate, profit factor, max drawdown, tail loss, time-to-exit, turnover, exposure, trade count, fill ratio, and distribution of realized multiples.
- Compare against simple baselines and report confidence intervals. Synthetic fixtures are not market evidence.
- Require minimum sample and independent review before promotion. A high win rate alone is insufficient; a strategy with rare catastrophic losses can still be unacceptable.

## Immediate implementation sequence

1. Preserve the existing scanner and M6 gates as the production baseline.
2. Research provider rights and free/public data coverage for new-pool discovery, market cap/circulating supply, holder distribution and liquidity/authority evidence. No account, key, paid plan or private data.
3. Build an isolated, read-only candidate snapshot schema and fixtures.
4. Add deterministic tests for unknown/missing/stale fields, spoofed symbols, mint mismatches, supply/market-cap uncertainty, concentration and disappearing liquidity.
5. Implement strategy interfaces in an isolated research module; do not connect to production PAPER orders yet.
6. Run walk-forward/OOS comparisons with realistic costs and dead-token coverage.
7. Only after independent evidence, propose a separately reviewed PAPER integration PR. No LIVE integration.

## Explicit non-goals

- No promise of 2x–10,000x outcomes, high win rate, or guaranteed profit.
- No unlimited positions or unrestricted exposure.
- No bypass of existing M6, identity, data-rights or security controls.
- No live orders, wallet connection, credentials, withdrawals, deposits, leverage, margin, shorts or derivatives.
- No MEME_INTEL integration or changes to protected paths.
