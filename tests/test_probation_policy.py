from decimal import Decimal
import unittest

from markets.research.probation_policy import build_probation_arms, strict_probation_policy
from markets.research.portfolio_allocator import SUPPORTED_STRATEGIES


class ProbationPolicyTests(unittest.TestCase):
    def test_single_market_expands_to_each_supported_strategy(self):
        arms = build_probation_arms(("BTCUSDT",))
        self.assertEqual(len(arms), len(SUPPORTED_STRATEGIES))
        self.assertEqual({arm.market_symbol for arm in arms}, {"BTCUSDT"})
        self.assertEqual({arm.strategy_id for arm in arms}, set(SUPPORTED_STRATEGIES))
        self.assertTrue(all(arm.arm_id == f"{arm.strategy_id}@{arm.market_symbol}" for arm in arms))

    def test_arm_order_is_deterministic_across_input_order(self):
        forward = build_probation_arms(("BTCUSDT", "ETHUSDT"))
        reverse = build_probation_arms(("ETHUSDT", "BTCUSDT"))
        self.assertEqual(forward, reverse)

    def test_multiple_spot_markets_form_cartesian_strategy_arms(self):
        arms = build_probation_arms(("BTCUSDT", "ETHUSDT"))
        self.assertEqual(len(arms), 2 * len(SUPPORTED_STRATEGIES))
        self.assertEqual(len({arm.arm_id for arm in arms}), len(arms))

    def test_empty_duplicate_or_noncanonical_market_allowlist_is_rejected(self):
        for symbols in ((), ("BTCUSDT", "BTCUSDT"), ("BTCUSDT.P",), ("btcusdt",), ("BTC-USDT",)):
            with self.subTest(symbols=symbols), self.assertRaises(ValueError):
                build_probation_arms(symbols)

    def test_policy_enforces_user_win_rate_and_independent_folds(self):
        policy = strict_probation_policy()
        self.assertEqual(policy.min_win_rate, Decimal("0.70"))
        self.assertEqual(policy.min_oos_folds, 4)
        self.assertEqual(policy.min_trades_per_fold, 60)
        self.assertEqual(policy.min_total_oos_trades, 240)
        self.assertEqual(policy.required_regimes, ("high_volatility", "low_volatility", "range", "trend"))

    def test_policy_also_requires_net_edge_profit_factor_and_drawdown_guards(self):
        policy = strict_probation_policy()
        self.assertEqual(policy.min_net_expectancy_bps, Decimal("5"))
        self.assertEqual(policy.min_profit_factor, Decimal("1.50"))
        self.assertEqual(policy.max_drawdown_pct, Decimal("10"))
        self.assertEqual(policy.max_worst_trade_loss_bps, Decimal("200"))
        self.assertEqual(policy.familywise_alpha, Decimal("0.01"))


if __name__ == "__main__":
    unittest.main()
