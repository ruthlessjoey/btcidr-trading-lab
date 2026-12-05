"""Exact one-sided binomial sign test for net trade-return signs.

Tests H1: P(net trade return > 0) > 0.5 against H0: p <= 0.5.
Zero-return ties are excluded. The test assumes independent, identically
distributed nonzero trade signs; it does not test mean expectancy, payoff
magnitude, or serial dependence and is not proof of a profitable edge.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, localcontext
from math import comb

STATISTICAL_TEST_ID = "exact_binomial_sign_v1"
MAX_SIGN_TEST_OBSERVATIONS = 4096


@dataclass(frozen=True)
class SignTestResult:
    test_id: str
    alternative: str
    null_win_probability: Decimal
    observations: int
    wins: int
    losses: int
    ties: int
    p_value: Decimal
    p_value_numerator: int
    p_value_denominator: int


def _finite_decimal(value: object) -> Decimal:
    if isinstance(value, bool):
        raise ValueError("net returns must not be boolean")
    try:
        result = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError("every net return must be a finite decimal") from exc
    if not result.is_finite():
        raise ValueError("every net return must be a finite decimal")
    return result


def _upper_tail_numerator(n: int, wins: int) -> int:
    if wins <= 0:
        return 1 << n
    if wins > n // 2:
        term = comb(n, wins)
        total = term
        for k in range(wins, n):
            term = term * (n - k) // (k + 1)
            total += term
        return total
    term = 1
    lower = term
    for k in range(0, wins - 1):
        term = term * (n - k) // (k + 1)
        lower += term
    return (1 << n) - lower


def compute_exact_sign_test(net_returns_bps: tuple[object, ...]) -> SignTestResult:
    """Compute a one-sided exact binomial sign-test p-value from net returns."""
    if not isinstance(net_returns_bps, tuple):
        raise TypeError("net_returns_bps must be an immutable tuple")
    if len(net_returns_bps) > MAX_SIGN_TEST_OBSERVATIONS:
        raise ValueError("sign-test observation count exceeds the configured bound")
    wins = losses = ties = 0
    for value in net_returns_bps:
        result = _finite_decimal(value)
        if result > 0:
            wins += 1
        elif result < 0:
            losses += 1
        else:
            ties += 1
    observations = wins + losses
    if observations == 0:
        numerator = 1
        denominator = 1
    else:
        numerator = _upper_tail_numerator(observations, wins)
        denominator = 1 << observations
    with localcontext() as context:
        context.prec = 50
        p_value = Decimal(numerator) / Decimal(denominator)
    return SignTestResult(
        test_id=STATISTICAL_TEST_ID,
        alternative="greater",
        null_win_probability=Decimal("0.5"),
        observations=observations,
        wins=wins,
        losses=losses,
        ties=ties,
        p_value=p_value,
        p_value_numerator=numerator,
        p_value_denominator=denominator,
    )
