# Spot universe screen V1

Status: research-only deterministic screening contract.

## Purpose

Reduce the research search space before running strategy hypotheses. The
screen is deliberately conservative: it excludes non-spot instruments,
unapproved venues and quote assets, inactive markets, stablecoin bases,
common leveraged/inverse token suffixes, thin 24-hour activity, wide spreads,
new listings, stale snapshots, and duplicate venue/symbol identities.

## Initial policy used by the isolated tests

- Venue allowlist: Binance and Kraken identifiers (connector-supplied identity).
- Quote allowlist: USDT and USDC.
- Minimum reported 24-hour quote volume: 1,000,000 quote units.
- Minimum reported 24-hour trade count: 1,000.
- Maximum observed top-of-book spread: 50 basis points.
- Minimum listing age: 30 days.
- Maximum snapshot age: 120 seconds.
- Future timestamp tolerance: 5 seconds.
- Excludes configured stablecoin base assets and common leveraged/inverse suffixes.

These are conservative research-screen defaults for a first candidate filter,
not universal liquidity guarantees, not venue-verified fee assumptions, and
not a claim that a screened market is safe to trade. Thresholds require
calibration against each venue's quote denomination and market microstructure.
The initial allowlist does not imply that any particular venue adapter or data
retention right has been approved.

## Contract and hard boundaries

\`screen_market\` and \`screen_universe\` consume caller-supplied snapshots only.
They perform no network requests and persist nothing. Output \`SCREEN_PASS\`
means only that supplied metadata passed this initial screen. It does not
authenticate the provider, establish data rights, admit historical candles,
prove point-in-time listing continuity, validate token contracts, or establish
market depth beyond the supplied top-of-book snapshot.

Every result permanently sets \`research_admitted\`, \`paper_eligible\`, and
\`execution_authorized\` to false. A separate rights/provenance admission gate,
historical dataset integrity checks, strategy evaluation, and the existing M6
risk authority remain mandatory. This module has no order, wallet, or LIVE
execution code and must not be used to bypass protected risk modules.

## Validation

The isolated unittest suite covers spot-only enforcement, venue/quote
allowlists, activity and spread thresholds, freshness, listing age, malformed
metrics, stablecoin/leveraged exclusions, duplicate identities, deterministic
ordering, and fail-closed policy validation. CI is configured for Python 3.11
and 3.13. Passing synthetic tests is mechanical contract evidence only, not
market performance evidence.
