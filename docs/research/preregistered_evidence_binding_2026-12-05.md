# Preregistered hypothesis to OOS evidence binding

Date: 5 December 2026

## Purpose

This contract closes a linkage gap between the strategy-hypothesis registry and the offline walk-forward evaluator. Previously, the evaluator accepted a caller-supplied hypothesis digest, family digest, family count, strategy identifier, parameter digest, and source-rights evidence identifier independently. This binding requires those values to identify one exact member of the complete preregistered family.

## Checks

The binding:
- Revalidates the complete hypothesis family and recomputes its canonical family digest.
- Requires the evaluation's family digest and tested-hypothesis count to equal that complete registry result.
- Requires the evaluation hypothesis digest to identify exactly one registered family member.
- Requires strategy ID, frozen parameter digest, source-rights evidence reference, cost-model ID, risk-policy ID, and test-plan ID to match that member.
- The walk-forward evaluator now requires and validates those three execution-context identifiers; the binding rejects any mismatch rather than merely echoing registry values.

The binding is deterministic and offline. It does not run the walk-forward evaluator; callers must separately pass the same evidence through the evaluator and preserve the returned binding with the result.

## Security and evidence limits

- Hashes bind normalized declarations; they are not signatures and do not prove who registered a hypothesis.
- Matching a source-rights evidence ID does not verify the underlying licence, rights, retention permission, or data provenance.
- Dataset SHA-256 is still a caller-supplied reference; this module does not open or hash dataset bytes.
- The registry cannot prove that all attempted variants were declared. The walk-forward evaluator now computes its own exact binomial sign-test p-value from net OOS returns; the test assumes independent, identically distributed nonzero signs and does not correct serial dependence or test mean expectancy.
- The evaluator validates identifier syntax and binds declared IDs, but it does not execute or independently verify the actual cost-model, risk-policy, or test-plan implementation. The caller must still prove that the referenced implementations match the declarations.
- This does not authorize PAPER or LIVE activity. All authority flags remain absent/false in the upstream evaluator.

## Required follow-up

Before any real-data evaluation, independently admit a point-in-time dataset with verified byte-level provenance and durable research rights, then independently review the statistical test and cost model. No provider is admitted by this change.
