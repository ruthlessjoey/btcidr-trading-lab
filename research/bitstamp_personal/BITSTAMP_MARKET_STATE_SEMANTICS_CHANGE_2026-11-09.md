# Bitstamp market-state semantics change — 9 November 2026

## Official source statement

Bitstamp's official API documentation changelog entry dated 2026-11-09 states that:
- GET /api/v2/markets/ responses now include a separate matching field with Enabled/Disabled states.
- trading now reports order entry.
- trading stays Enabled during a no-matching halt when limit orders can still be placed and cancelled; previously it was Disabled.
- Operational state: trading Enabled, matching Enabled.
- No-matching halt: trading Enabled, matching Disabled; limit orders may be placed/cancelled but nothing is matched; instant and market orders are rejected.
- Full trade halt: trading Disabled, matching Disabled; no order-entry actions are permitted.

Source: https://www.bitstamp.net/api/ (Changelog, 2026-11-09; Market info → Markets).

## Why this changes historical interpretation

A single old trading value of Disabled is ambiguous: under the earlier documented behavior it could represent either a no-matching trade halt or a full trade halt. It cannot be converted into both the canonical order-entry state and matching state without separate independent evidence. Likewise, market-order availability must not be inferred from the old trading field.

The frozen research window runs from 2024-01-01 through 2026-11-01, so its entire historical scope predates the 2026-11-09 documentation change. Every interval therefore uses the explicit legacy semantics contract; the old single field is not silently reinterpreted.

## Versioned evidence contract

The future status timeline verifier and mask now require a per-interval status_semantics_version:

- BITSTAMP_MARKETS_API_V2_PRE_2026_11_09_EXPLICIT: allowed only when the interval end is at or before 2026-11-09T00:00:00Z, and only with three separate field-specific evidence references:
  - order-entry/trading state;
  - matching state;
  - instant/market-order state.
  Each reference uses its own evidence type and is hash-pinned.
- BITSTAMP_MARKETS_API_V2_POST_2026_11_09: allowed only when interval start is at or after 2026-11-10T00:00:00Z, and must not carry legacy reconstruction evidence.

The public changelog gives a date but not an exact effective timestamp. To avoid pretending to know the rollout time, the entire UTC date 2026-11-09 is conservatively treated as ambiguous. Any interval that touches that date is rejected; a full history crossing this day cannot pass until an exact authoritative effective timestamp is supplied.

Every interval cites the official market-state semantics document. The Ed25519 reviewers must also sign an explicit reviewed_status_semantics attestation. The availability mask carries the semantics version forward, and the runner records the versions used in its output.

## Current research disposition

- No market API endpoint was called.
- No historical state is inferred from the new current endpoint fields.
- No legacy trading=Disabled value is mapped to matching=Enabled or Disabled by assumption.
- The three separate legacy state source IDs remain required; if those records are unavailable, that interval and market fail closed.
- The current production/future verifier remains disabled by unset status and reviewer trust-root hashes.
- The seven market histories remain INCOMPLETE / NOT VERIFIED and data-use rights remain NOT VERIFIED.
