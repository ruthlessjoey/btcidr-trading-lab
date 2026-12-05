# Frozen strategy parameter byte verification

Date: 5 December 2026

## Purpose

The hypothesis registry stores a SHA-256 parameter digest, but a digest string alone does not prove that a concrete parameter document exists or that its bytes match the frozen declaration. This helper provides a bounded, offline byte-verification step for later strategy implementation and evaluation.

## Contract

- Accept only immutable `bytes`, from 1 through 65,536 bytes.
- Decode strict UTF-8 and parse JSON while rejecting duplicate object keys and non-standard constants such as NaN/Infinity.
- Require a non-empty JSON object root.
- Require the original bytes to equal the canonical encoding produced by sorted keys, compact separators, ASCII escaping and no trailing newline.
- Recompute SHA-256 over the exact original bytes and compare it with the expected digest.
- A hypothesis wrapper first validates the full frozen hypothesis declaration, then compares its `parameter_sha256` with the exact byte digest.

## Limits

- Canonical JSON and a matching digest prove byte identity relative to the supplied hypothesis; they do not prove authorship, timestamp, approval, or signature.
- This helper does not interpret parameter meanings or prove a signal implementation follows the parameter document.
- It does not authenticate source rights, market data, provider evidence, or statistical test validity.
- It does not persist bytes or integrate with the production runner/M6.
- No signals, PAPER eligibility, or LIVE authority are added.

## Follow-up

A later strategy implementation must define a reviewed mapping from each canonical parameter key to deterministic signal code, with tests proving the code consumes the exact verified parameter document. Do not invent thresholds or substitute synthetic values for owner-approved strategy rules.
