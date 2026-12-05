# Typed strategy rule and frozen-parameter binding contract

Date: 5 December 2026

## Purpose

The research registry previously stored entry, exit and invalidation conditions as free text. This contract introduces a typed declarative rule structure and binds its parameter references to exact canonical parameter bytes already verified by the parameter-byte integrity gate.

A rule condition contains a stable feature identifier, a fixed comparison operator, a parameter key and an explicit unit. Each entry, exit and invalidation group declares `all` or `any` semantics. Supported comparison operators are `gt`, `gte`, `lt`, `lte`, `eq` and `ne`.

The parameter document is canonical JSON with schema version 1 and a non-empty `parameters` object. Each parameter key maps to a numeric value and unit. Compilation rejects missing keys, unsupported operators, unit mismatches, unknown schemas, duplicate conditions, invalid numbers, and digest mismatches.

## Deterministic output

The compiler canonicalizes condition ordering, binds each parameter reference to its frozen numeric value and unit, and produces a deterministic JSON plan and SHA-256 digest. The compiler preserves the strategy family identifier and exact parameter-byte digest.

No parameter thresholds are supplied by this module. Parameter values must already exist in owner-approved frozen bytes and be registered before evaluation.

## Explicit non-capabilities

This is a declarative contract compiler, not a trading signal engine. It does not define or calculate feature values, indicators, candle semantics, market events, or execution actions. It does not evaluate rules against market data, produce entry/exit signals, optimize values, access providers, persist state, or connect to M6/PAPER/LIVE execution. A separate reviewed feature catalog and deterministic feature-calculation implementation would be required before any signal evaluation.

The result always has `paper_eligible=false` and `execution_authorized=false`. Synthetic tests validate schema and binding mechanics only, not strategy behavior, profitability or data rights.
