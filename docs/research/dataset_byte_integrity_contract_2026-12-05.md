# Research dataset byte-integrity contract

Date: 5 December 2026

## Purpose

Provide a streaming, offline check that a local dataset candidate's bytes match a declared manifest. This is a precondition for later provenance and rights review, not a dataset admission decision.

## Checks

- Validate stable identifiers for dataset, market scope, instrument, venue, provider, endpoint and capture.
- Require a positive timeframe, record count, byte length and supported schema version.
- Require timezone-aware capture/window timestamps and a positive dataset window.
- Stream local byte chunks without loading the full dataset into memory.
- Enforce exact declared byte length and SHA-256.
- Produce a deterministic SHA-256 of the normalized manifest for later evidence binding.

## Deliberate non-admission

The result always sets `research_admitted=False`, `paper_eligible=False` and `execution_authorized=False`. A matching byte digest proves only that the bytes match the caller-supplied manifest.

This module does not:
- Authenticate the provider, endpoint, capture event or timestamps.
- Parse candle rows or verify record count, chronological continuity, completeness or point-in-time availability.
- Verify licensing, retention, attribution, redistribution or derived-data rights.
- Verify signatures, trusted reviewer identities or a provider trust root.
- Persist, publish, fetch, or trade on the dataset.

## Required next gates

Before a dataset can support backtesting, independently authenticate source provenance and capture timestamps, parse and validate every record against a versioned schema, verify complete point-in-time coverage, and obtain explicit durable research/retention rights. Until then, candidate datasets remain unadmitted.
