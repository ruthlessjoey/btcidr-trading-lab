from decimal import Decimal
from datetime import datetime, timedelta, timezone
import unittest

from markets.research.probation_policy import build_probation_arms, strict_probation_policy
from markets.research.portfolio_allocator import SUPPORTED_STRATEGIES
from markets.research.cost_model import COST_MODEL_SHA256
from markets.research.walk_forward import (
    TradeRecord, WalkForwardEvidence, WalkForwardFold, evaluate_walk_forward,
)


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

    def test_policy_integrates_with_walk_forward_evaluator_using_synthetic_mechanics_only(self):
        # Synthetic records verify gate wiring only; they are not market evidence.
        base = datetime(2025, 1, 1, tzinfo=timezone.utc)
        folds = []
        regimes = ("trend", "range", "high_volatility", "low_volatility")
        for fold_index, regime in enumerate(regimes):
            start = base + timedelta(days=10 + fold_index * 90)
            trades = []
            for i in range(60):
                entry = start + timedelta(days=i, hours=1)
                gross = Decimal("50") if i < 42 else Decimal("-5")
                trades.append(TradeRecord(
                    entry_at_utc=entry,
                    exit_at_utc=entry + timedelta(minutes=5),
                    gross_return_bps=gross,
                    fee_cost_bps=Decimal("5"),
                    spread_cost_bps=Decimal("4"),
                    slippage_cost_bps=Decimal("3"),
                    market_impact_cost_bps=Decimal("3"),
                ))
            folds.append(WalkForwardFold(
                name=f"fold_{fold_index}",
                regime=regime,
                train_start_utc=base,
                train_end_utc=start - timedelta(days=2),
                oos_start_utc=start,
                oos_end_utc=start + timedelta(days=60),
                embargo_seconds=3600,
                trades=tuple(trades),
            ))
        evidence = WalkForwardEvidence(
            strategy_id="volume_ignition",
            hypothesis_sha256="a" * 64,
            parameter_sha256="b" * 64,
            dataset_sha256="c" * 64,
            source_rights_evidence_id="synthetic-test-only",
            cost_model_id="round_trip_costs_v1",
            risk_policy_id="paper_risk_v1",
            test_plan_id="probation_test_v1",
            hypothesis_family_sha256="d" * 64,
            hypotheses_tested=6,
            folds=tuple(folds),
            cost_model_sha256=COST_MODEL_SHA256,
        )
        result = evaluate_walk_forward(evidence, strict_probation_policy())
        self.assertTrue(result.accepted, result.failure_reasons)
        self.assertEqual(result.total_oos_trades, 240)
        self.assertTrue(all(item.win_rate == Decimal("0.7") for item in result.fold_metrics))
        self.assertFalse(result.paper_eligible)
        self.assertFalse(result.execution_authorized)

    def test_policy_also_requires_net_edge_profit_factor_and_drawdown_guards(self):
        policy = strict_probation_policy()
        self.assertEqual(policy.min_net_expectancy_bps, Decimal("5"))
        self.assertEqual(policy.min_profit_factor, Decimal("1.50"))
        self.assertEqual(policy.max_drawdown_pct, Decimal("10"))
        self.assertEqual(policy.max_worst_trade_loss_bps, Decimal("200"))
        self.assertEqual(policy.familywise_alpha, Decimal("0.01"))


if __name__ == "__main__":
    unittest.main()
