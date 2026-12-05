# Strategy hypothesis preregistration contract

Date: 5 December 2026

## Purpose

The six names in the research allocator are strategy families, not implemented or validated trading strategies. This registry requires every candidate variant to declare its market scope, timeframe, holding period, cooldown, entry rules, exit rules, invalidation rules, frozen parameter digest, cost-model identifier, risk-policy identifier, source-rights evidence reference, test-plan identifier, and registration/evaluation timestamps.

It does not generate signals, choose parameters, access data, persist records, calculate profitability, or authorize PAPER/LIVE execution.

## Family completeness and canonical identity

A family contains the complete declared set of hypothesis variants that were considered under one test plan. The declared count must equal the supplied tuple size. Hypothesis IDs must be unique. All family members must share a test-plan ID and evaluation-start timestamp. Each hypothesis must have been registered before that evaluation start.

The registry canonicalizes each hypothesis payload and computes its SHA-256 digest. It then sorts by hypothesis ID and hashes the family ID, declared count, hypothesis digests, test-plan ID, and evaluation start to produce a deterministic family digest. Input ordering therefore does not change the family digest; changing a rule, parameter digest, cost/risk model ID, or other registered field changes it.

The family digest is intended to be passed into the walk-forward evidence record together with the exact number of hypotheses tested. The Bonferroni gate in that evaluator then adjusts the supplied p-value using this declared family size.

## Limits

- A SHA-256 digest binds bytes/normalized fields; it is not a digital signature or proof of who registered them.
- This module does not persist the registry or prove that every attempted variant was included. Completeness depends on the research process and independent audit.
- Free-text entry/exit/invalidation descriptions are a declaration, not executable rules. A later signal implementation must map them to deterministic, reviewed rule code and test the mapping against the frozen specification.
- The registry does not verify source-rights evidence, dataset provenance, parameter bytes, statistical-test correctness, market scope semantics, or provider identity.
- No strategy thresholds or parameter values are invented here. They must be explicitly specified, preregistered, and reviewed before data evaluation.
- All work remains offline, spot-only, long-only, PAPER-only. No production runner, M6, wallet, exchange, or order path is connected.

## Required next evidence

For each strategy family, a reviewer must be able to retrieve the exact preregistration record, complete variant family, deterministic family digest, parameter bytes, test plan, cost model, risk policy, data-selection policy, and independently sourced point-in-time dataset. Only then can a deterministic signal implementation and walk-forward evaluation be meaningfully assessed.
