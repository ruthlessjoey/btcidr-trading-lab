# Exact binomial sign-test contract

Date: 5 December 2026

## Purpose

The offline walk-forward evaluator computes a one-sided exact binomial sign test from the net return of every supplied out-of-sample trade. It no longer accepts a caller-supplied p-value or caller-selected test identifier.

The fixed test is `exact_binomial_sign_v1`:

- Null hypothesis: the probability of a positive net trade return is at most 0.5.
- Alternative: the probability of a positive net trade return is greater than 0.5.
- Positive and negative net returns are counted; exact zero returns are reported as ties and excluded from the effective sign-test sample.
- The p-value is the exact upper tail of a Binomial(n, 0.5) distribution. The numerator and denominator are retained as integers, and the family-wise alpha gate compares the rational value exactly rather than relying on rounded display decimals.
- The existing Bonferroni adjustment multiplies this computed p-value by the preregistered hypothesis-family count, capped at 1.

## Assumptions and limitations

The sign test assumes independent, identically distributed nonzero trade signs. The current serial trade records may still be autocorrelated or regime-clustered; this implementation does not estimate or correct serial dependence. The test evaluates the probability of a positive trade sign, not average return, payoff magnitude, expected value, or portfolio performance. A strategy can pass a sign test and still have negative net expectancy if losses are larger than wins. The walk-forward evaluator's separate net-expectancy, drawdown, worst-loss, per-fold and sample-size gates remain mandatory.

This test does not prove that the tested hypothesis family is complete, that the supplied trade records are authentic, or that a source grants durable research rights. Family completeness, byte integrity, provenance, coverage and rights remain separate gates. Synthetic tests validate arithmetic and fail-closed mechanics only; they are not market-performance evidence.

The test accepts at most 4,096 observations to bound exact-integer work. The evaluator remains research-only and always reports PAPER eligibility and execution authorization as false.
