from __future__ import annotations

import unittest
from decimal import Decimal

from markets.research.statistical_test import (
    MAX_SIGN_TEST_OBSERVATIONS,
    STATISTICAL_TEST_ID,
    compute_exact_sign_test,
)


class ExactSignTestTests(unittest.TestCase):
    def test_all_wins_have_exact_binomial_tail(self):
        result = compute_exact_sign_test((1, 2, 3, 4, 5, 6))
        self.assertEqual(result.p_value, Decimal("0.015625"))
        self.assertEqual((result.p_value_numerator, result.p_value_denominator), (1, 64))
        self.assertEqual((result.observations, result.wins, result.losses, result.ties), (6, 6, 0, 0))

    def test_four_wins_two_losses_has_exact_tail(self):
        result = compute_exact_sign_test((1, 1, 1, 1, -1, -1))
        self.assertEqual(result.p_value, Decimal("0.34375"))

    def test_ties_are_excluded_from_effective_sample(self):
        result = compute_exact_sign_test((1, 0, -1, 0))
        self.assertEqual((result.observations, result.wins, result.losses, result.ties), (2, 1, 1, 2))
        self.assertEqual(result.p_value, Decimal("0.75"))

    def test_all_ties_produce_non_significant_result(self):
        result = compute_exact_sign_test((0, Decimal("0.0")))
        self.assertEqual(result.observations, 0)
        self.assertEqual(result.ties, 2)
        self.assertEqual(result.p_value, Decimal("1"))

    def test_negative_only_returns_produce_unit_p_value(self):
        self.assertEqual(compute_exact_sign_test((-1, -2, -3)).p_value, Decimal("1"))

    def test_test_identity_and_alternative_are_fixed(self):
        result = compute_exact_sign_test((1, -1))
        self.assertEqual(result.test_id, STATISTICAL_TEST_ID)
        self.assertEqual(result.test_id, "exact_binomial_sign_v1")
        self.assertEqual(result.alternative, "greater")
        self.assertEqual(result.null_win_probability, Decimal("0.5"))

    def test_nonfinite_boolean_and_invalid_values_are_rejected(self):
        for values in ((True,), (Decimal("NaN"),), ("not-a-number",)):
            with self.subTest(values=values), self.assertRaises(ValueError):
                compute_exact_sign_test(values)

    def test_list_is_rejected_to_preserve_immutable_input(self):
        with self.assertRaises(TypeError):
            compute_exact_sign_test([1, -1])

    def test_observation_limit_is_enforced(self):
        with self.assertRaises(ValueError):
            compute_exact_sign_test(tuple(1 for _ in range(MAX_SIGN_TEST_OBSERVATIONS + 1)))


if __name__ == "__main__":
    unittest.main()
