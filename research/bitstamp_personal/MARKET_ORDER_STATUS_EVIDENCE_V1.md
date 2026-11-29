# Market-order status evidence V1 — future version gate

## Purpose

The current V2 point-in-time evidence verifier requires every status interval to remain fully enabled and does not represent temporary trading halts, no-matching intervals or post-only periods. This separate V1 verifier defines a fail-closed path for a future preregistered version that must record both Enabled and Disabled status intervals across the entire per-market research window.

## Evidence contract

- Exact frozen seven-market universe; no silent substitutions.
- Each market has the exact pair identity, SPOT classification, global scope, first listing timestamp, first matching-enabled timestamp and first instant/market-order-enabled timestamp.
- The first eligible hourly candle open is the ceiling of the full market-order-enable time, clamped to the frozen 2024-01-01 research start.
- Every market status interval is explicit, contiguous, non-overlapping and covers its full window through the frozen end timestamp.
- Each interval records order entry (trading), matching and instant/market order availability as exact Enabled / Disabled values. Market orders cannot be Enabled while trading or matching is Disabled.
- Every listing, market-order enable and status interval references the correct official-source evidence type.
- Every source extract is a bounded local JSON file under evidence/source_captures, hash-verified, HTTPS host-allowlisted and identity-bound to its manifest source record.
- Personal noncommercial data rights must be explicitly accepted from a hash-pinned source. Two distinct reviewers must attest to the same evidence digest and explicitly review market identity, order-enable times, interval coverage, disabled intervals and data rights.
- The accepted digest must be explicitly pinned. The module ships with the expected digest unset and therefore fails closed by default.

## Output and use

The verifier returns per-market eligible starts and normalized status intervals. Those intervals can be passed to market_order_availability.build_market_order_availability_mask to create an exact candle-open execution mask.

## Deliberate non-integration

This is not wired into the frozen V2 manifest, loader, research runner or promotion gate. It is a future-version contract only. A new preregistration amendment, complete official evidence, written data-rights clarification, exact source snapshot capture, two independent reviewer attestations and owner approval are required before it can be adopted for a real dataset run.

## Trust limitations

Local SHA-256 proves the committed extract bytes match the manifest; it does not authenticate the origin website or prove the full meaning of the source. Reviewer IDs and booleans are structural attestations, not cryptographic identities. Reviewers must authenticate independently outside the module. A finite Statuspage incident feed is not a continuous pair-specific status ledger. No missing interval may be assumed operational.

No provider request, account access, market-data download, backtest, PAPER execution or LIVE trading is performed by this module.


## Optional execution-mask propagation

The research runner accepts the V1 mask only as an explicit optional argument and passes the exact same full-history Boolean list through every strategy/base/two-times cost fold, buy-and-hold benchmark, and cost/impact sensitivity replay. It reports a hash of the mask and per-result blocked-open counts. Because the frozen V2 promotion gate does not bind a verified status-timeline digest, supplying a mask automatically blocks the promotion screen. This is a future-version research path only, not a change to V2 preregistration or production trading.


## Additional evidence field validation

Source publication dates are checked with calendar-date parsing after the `YYYY-MM-DD` shape check; impossible dates are rejected. Captured JSON must contain schema version 1 as an actual integer, not a Boolean that compares equal to integer 1. Negative tests cover both cases.


## Market identity binding at the mask boundary

Normalized status intervals now carry the verified `market_symbol` and exact `pair`. The availability mask requires these same values and an explicit status timeline digest, and rejects an interval list from another market. The runner then requires the structured mask object and validates its market identity, timeline digest syntax, candle count, start/end coverage and blocked-open index against the target dataset. This is an additional cross-market contamination guard; the mask builder still does not perform source authentication itself.


## Cryptographic reviewer authenticity and immutable trust root

Reviewer checkboxes and reviewer names in the manifest are not accepted as independent proof. Each attestation carries a detached Ed25519 signature over canonical, domain-separated bytes containing the evidence digest, reviewer ID, ACCEPTED status and every required review flag. The verifier uses OpenSSL `pkeyutl` to verify the 64-byte signature against a trusted Ed25519 public key.

The public-key registry is separate from the evidence manifest, has its own strict canonical schema and SHA-256, and can contain only ACTIVE reviewer keys. The registry hash must match `EXPECTED_REVIEWER_REGISTRY_SHA256`, a verifier-owned constant; the public verify function does not allow callers to supply or override that pin. It also requires distinct reviewer IDs and distinct public-key fingerprints.

`EXPECTED_REVIEWER_REGISTRY_SHA256` remains `None`; no real reviewer registry, identities or public keys are committed. The loader and verifier therefore fail closed. The registry cannot be enabled until two independent reviewer identities are verified out-of-band, their public keys are approved, a canonical registry file is committed, and its hash is pinned through a reviewed code change. Throwaway keys used in tests are synthetic and must never be used for evidence acceptance.

OpenSSL is a runtime requirement for Ed25519 verification. The tested GitHub Actions Ubuntu runner provides it; other execution environments must verify that `openssl pkeyutl` supports Ed25519 before using the future gate.


## Production trust-root readiness checkpoint

The public verifier reads the separately supplied trusted-key registry bytes but derives the expected registry digest only from verifier constant `EXPECTED_REVIEWER_REGISTRY_SHA256`. There is no caller parameter for this trust pin. The default loader also rejects operation while the constant is `None`, and a dedicated test covers this production-entrypoint behavior. Synthetic unit tests can temporarily set the module constant only within their test process.

No real reviewer registry or public keys exist in the repository. This is intentionally not usable for evidence acceptance yet: real reviewer identities and keys must be authenticated out-of-band and approved before the exact registry digest is committed to the verifier constant. The current status-timeline digest is also unset.


## Verified production-loader fail-closed behavior

The production loader-level test creates a candidate manifest file but leaves `EXPECTED_REVIEWER_REGISTRY_SHA256` unset. Loading is rejected before a status timeline can be accepted. The verifier also has no public parameter for the expected trust-registry hash: it reads the value only from the module constant. Unit tests temporarily patch the constant in process only, using throwaway keys that are never committed. The same suite tests that missing OpenSSL and noncanonical trust-registry JSON fail closed.


## Verifier-owned digest pins and canonical cryptographic encodings

The expected status-timeline evidence hash and expected trusted-reviewer-registry hash are both module constants. The public verify function has no argument to choose either expected digest. The production loader requires the reviewer-registry pin and then invokes the verifier, which independently requires the status-manifest pin. Both constants remain None. A loader-level regression test proves failure when the registry pin is unset and another proves failure when only the registry pin is temporarily present while the status pin is unset.

Trusted Ed25519 public-key Base64 and detached signature Base64 must be canonical: strict decode followed by Base64 re-encoding must reproduce the exact input string. Noncanonical encodings that decode to the same bytes are rejected. Both new negative cases pass under CI.


## Temporal semantics version is required for every status interval

The Bitstamp API docs changelog dated 2026-11-09 changed `trading` to mean order entry and added a separate `matching` field. The previous `trading` field semantics could not distinguish a no-matching halt from a full trade halt. Every timeline interval must now cite a status_semantics_version and an official semantics source. Legacy intervals require three different, independently sourced state references: order entry, matching and instant/market-order availability. Each has a dedicated evidence type; no field can be reconstructed from the old trading value alone. Reviewers cryptographically attest to reviewed_status_semantics.

Because the official changelog gives no rollout time, the full 2026-11-09 UTC date is blocked: legacy intervals must end at/before 2026-11-09T00:00:00Z, while post-change intervals may begin at/after 2026-11-10T00:00:00Z. Any interval touching that date fails closed. The fixed V1 window ends 2026-11-01 and therefore requires the legacy explicit evidence version for every interval.
