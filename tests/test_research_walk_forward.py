from __future__ import annotations

import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal, localcontext

from markets.research.cost_model import COST_MODEL_SHA256, calculate_trade_costs

from markets.research.walk_forward import (
    TradeRecord,
    WalkForwardEvidence,
    WalkForwardFold,
    WalkForwardPolicy,
    evaluate_walk_forward,
)

UTC = timezone.utc
BASE = datetime(2026, 1, 1, tzinfo=UTC)
HASH = "a" * 64


def policy(**changes):
    result = WalkForwardPolicy(
        min_oos_folds=2,
        min_trades_per_fold=3,
        min_total_oos_trades=6,
        familywise_alpha=Decimal("0.05"),
        required_regimes=("trend", "range"),
        min_win_rate=Decimal("0.66"),
        min_net_expectancy_bps=Decimal("5"),
        max_drawdown_pct=Decimal("10"),
        max_worst_trade_loss_bps=Decimal("100"),
        min_profit_factor=None,
    )
    return replace(result, **changes)


def trade(day, gross="50", fee="5", spread="4", slippage="3", impact="3", sequence=0):
    entry = BASE + timedelta(days=day, hours=1, minutes=sequence * 10)
    return TradeRecord(
        entry_at_utc=entry,
        exit_at_utc=entry + timedelta(minutes=5),
        gross_return_bps=Decimal(gross),
        fee_cost_bps=Decimal(fee),
        spread_cost_bps=Decimal(spread),
        slippage_cost_bps=Decimal(slippage),
        market_impact_cost_bps=Decimal(impact),
    )


def fold(name, regime, start_day, trades=None):
    start = BASE + timedelta(days=start_day)
    return WalkForwardFold(
        name=name,
        regime=regime,
        train_start_utc=BASE,
        train_end_utc=start - timedelta(days=2),
        oos_start_utc=start,
        oos_end_utc=start + timedelta(days=1),
        embargo_seconds=3600,
        trades=tuple(trades if trades is not None else (
            trade(start_day, "50", sequence=0),
            trade(start_day, "60", sequence=1),
            trade(start_day, "40", sequence=2),
        )),
    )


def evidence(folds=None, **changes):
    result = WalkForwardEvidence(
        strategy_id="volume_ignition",
        hypothesis_sha256=HASH,
        parameter_sha256=HASH,
        dataset_sha256=HASH,
        source_rights_evidence_id="rights-record-001",
        cost_model_id="round_trip_costs_v1",
        risk_policy_id="paper_risk_v1",
        test_plan_id="walk_forward_plan_v1",
        hypothesis_family_sha256="b" * 64,
        hypotheses_tested=1,
        folds=tuple(folds if folds is not None else (
            fold("f1", "trend", 10),
            fold("f2", "range", 20),
        )),
    )
    return replace(result, **changes)


class WalkForwardTests(unittest.TestCase):
    def test_costs_are_deducted_before_acceptance(self):
        result = evaluate_walk_forward(evidence(), policy())
        self.assertEqual(result.fold_metrics[0].average_cost_bps, Decimal("15"))
        self.assertEqual(result.fold_metrics[0].net_expectancy_bps, Decimal("35"))
        self.assertTrue(result.accepted)
        self.assertEqual(result.cost_model_id, "round_trip_costs_v1")
        self.assertEqual(result.cost_model_sha256, COST_MODEL_SHA256)

    def test_cost_model_aggregates_explicit_round_trip_components(self):
        result = calculate_trade_costs("50", "5", "4", "3", "3")
        self.assertEqual(result.total_cost_bps, Decimal("15"))
        self.assertEqual(result.net_return_bps, Decimal("35"))
        self.assertEqual(result.model_id, "round_trip_costs_v1")
        self.assertEqual(result.model_sha256, COST_MODEL_SHA256)

    def test_cost_model_arithmetic_ignores_caller_decimal_context(self):
        with localcontext() as context:
            context.prec = 6
            result = calculate_trade_costs(
                "12345678901234567890.1234", "0.0006", "0.0001", "0.0002", "0.0003"
            )
        self.assertEqual(result.total_cost_bps, Decimal("0.0012"))
        self.assertEqual(result.net_return_bps, Decimal("12345678901234567890.1222"))

    def test_cost_model_rejects_negative_nonfinite_and_over_100_percent_costs(self):
        with self.assertRaisesRegex(ValueError, "nonnegative"):
            calculate_trade_costs("50", "-1", "0", "0", "0")
        with self.assertRaisesRegex(ValueError, "finite decimal"):
            calculate_trade_costs("NaN", "0", "0", "0", "0")
        with self.assertRaisesRegex(ValueError, "greater than -10000"):
            calculate_trade_costs("-9990", "10", "0", "0", "0")

    def test_walk_forward_rejects_unregistered_cost_model_id(self):
        with self.assertRaisesRegex(ValueError, "unsupported cost_model_id"):
            evaluate_walk_forward(evidence(cost_model_id="unregistered_cost_model_v2"), policy())

    def test_walk_forward_rejects_unregistered_cost_model_digest(self):
        with self.assertRaisesRegex(ValueError, "cost_model_sha256"):
            evaluate_walk_forward(evidence(cost_model_sha256="c" * 64), policy())

        result = evaluate_walk_forward(evidence(), policy())
        self.assertEqual(result.fold_metrics[0].average_cost_bps, Decimal("15"))
        self.assertEqual(result.fold_metrics[0].net_expectancy_bps, Decimal("35"))
        self.assertTrue(result.accepted)

    def test_positive_gross_can_fail_after_realistic_costs(self):
        bad = fold("f1", "trend", 10, tuple(
            trade(10, "20", "10", "8", "5", "5", sequence=i) for i in range(3)
        ))
        result = evaluate_walk_forward(evidence((bad, fold("f2", "range", 20))), policy())
        self.assertFalse(result.accepted)
        self.assertIn("NET_EXPECTANCY_BELOW_FLOOR", result.fold_metrics[0].failure_reasons)

    def test_missing_required_regime_fails_closed(self):
        result = evaluate_walk_forward(
            evidence((fold("f1", "trend", 10), fold("f2", "trend", 20))),
            policy(),
        )
        self.assertFalse(result.accepted)
        self.assertTrue(any(x.startswith("REQUIRED_REGIME_MISSING:range") for x in result.failure_reasons))

    def test_all_folds_must_pass_not_only_pooled_average(self):
        weak = fold("f2", "range", 20, tuple(
            trade(20, "5", "5", "5", "5", "5", sequence=i) for i in range(3)
        ))
        result = evaluate_walk_forward(evidence((fold("f1", "trend", 10), weak)), policy())
        self.assertFalse(result.accepted)
        self.assertFalse(result.fold_metrics[1].passed)

    def test_train_and_embargo_must_end_before_oos(self):
        bad = replace(fold("f1", "trend", 10), train_end_utc=BASE + timedelta(days=10))
        with self.assertRaises(ValueError):
            evaluate_walk_forward(evidence((bad, fold("f2", "range", 20))), policy())

    def test_trade_must_be_wholly_inside_oos_window(self):
        outside = trade(9)
        bad = fold("f1", "trend", 10, (outside, trade(10, sequence=1), trade(10, sequence=2)))
        with self.assertRaises(ValueError):
            evaluate_walk_forward(evidence((bad, fold("f2", "range", 20))), policy())

    def test_overlapping_oos_folds_are_rejected(self):
        second = replace(
            fold("f2", "range", 20),
            oos_start_utc=BASE + timedelta(days=10, hours=12),
        )
        with self.assertRaises(ValueError):
            evaluate_walk_forward(evidence((fold("f1", "trend", 10), second)), policy())

    def test_overlapping_trades_inside_one_fold_are_rejected(self):
        first = trade(10, sequence=0)
        overlapping = replace(
            trade(10, sequence=1),
            entry_at_utc=BASE + timedelta(days=10, hours=1, minutes=2),
        )
        last = trade(10, sequence=2)
        bad = fold("f1", "trend", 10, (first, overlapping, last))
        with self.assertRaises(ValueError):
            evaluate_walk_forward(evidence((bad, fold("f2", "range", 20))), policy())

    def test_timezone_naive_timestamp_is_rejected(self):
        bad_trade = replace(trade(10), entry_at_utc=datetime(2026, 1, 11, 1))
        bad = fold("f1", "trend", 10, (bad_trade, trade(10, sequence=1), trade(10, sequence=2)))
        with self.assertRaises(ValueError):
            evaluate_walk_forward(evidence((bad, fold("f2", "range", 20))), policy())

    def test_costs_must_be_nonnegative(self):
        bad_trade = replace(trade(10), fee_cost_bps=Decimal("-1"))
        bad = fold("f1", "trend", 10, (bad_trade, trade(10, sequence=1), trade(10, sequence=2)))
        with self.assertRaises(ValueError):
            evaluate_walk_forward(evidence((bad, fold("f2", "range", 20))), policy())

    def test_ruin_level_loss_is_rejected(self):
        bad_trade = trade(10, gross="-10000", fee="0", spread="0", slippage="0", impact="0")
        bad = fold("f1", "trend", 10, (bad_trade, trade(10, sequence=1), trade(10, sequence=2)))
        with self.assertRaises(ValueError):
            evaluate_walk_forward(evidence((bad, fold("f2", "range", 20))), policy())

    def test_insufficient_trade_count_fails(self):
        bad = fold("f1", "trend", 10, (trade(10, sequence=0), trade(10, sequence=1)))
        result = evaluate_walk_forward(evidence((bad, fold("f2", "range", 20))), policy())
        self.assertFalse(result.accepted)
        self.assertIn("INSUFFICIENT_OOS_TRADES", result.fold_metrics[0].failure_reasons)

    def test_minimum_profit_factor_fails_when_undefined(self):
        only_winners = fold("f1", "trend", 10, tuple(
            trade(10, sequence=i) for i in range(3)
        ))
        result = evaluate_walk_forward(
            evidence((only_winners, fold("f2", "range", 20))),
            policy(min_profit_factor=Decimal("1.1")),
        )
        self.assertFalse(result.accepted)
        self.assertIn(
            "PROFIT_FACTOR_BELOW_FLOOR_OR_UNDEFINED",
            result.fold_metrics[0].failure_reasons,
        )

    def test_bad_hash_or_unsupported_strategy_is_rejected(self):
        with self.assertRaises(ValueError):
            evaluate_walk_forward(evidence(hypothesis_sha256="not-a-hash"), policy())
        with self.assertRaises(ValueError):
            evaluate_walk_forward(evidence(strategy_id="martingale"), policy())

    def test_duplicate_fold_names_are_rejected(self):
        with self.assertRaises(ValueError):
            evaluate_walk_forward(
                evidence((fold("same", "trend", 10), fold("same", "range", 20))),
                policy(),
            )

    def test_total_sample_size_gate_fails_closed(self):
        result = evaluate_walk_forward(
            evidence(),
            policy(min_total_oos_trades=7),
        )
        self.assertFalse(result.accepted)
        self.assertEqual(result.total_oos_trades, 6)
        self.assertIn("INSUFFICIENT_TOTAL_OOS_TRADES", result.failure_reasons)

    def test_bonferroni_adjustment_accounts_for_all_tested_hypotheses(self):
        result = evaluate_walk_forward(
            evidence(hypotheses_tested=10),
            policy(),
        )
        self.assertEqual(result.sign_test.p_value, Decimal("0.015625"))
        self.assertEqual(result.bonferroni_adjusted_p_value, Decimal("0.15625"))
        self.assertFalse(result.accepted)
        self.assertIn("MULTIPLE_TEST_ADJUSTED_P_VALUE_ABOVE_ALPHA", result.failure_reasons)

    def test_adjusted_p_value_passes_only_below_familywise_alpha(self):
        result = evaluate_walk_forward(evidence(), policy())
        self.assertEqual(result.sign_test.p_value, Decimal("0.015625"))
        self.assertEqual(result.bonferroni_adjusted_p_value, Decimal("0.015625"))
        self.assertTrue(result.accepted)

    def test_hypothesis_family_size_and_digest_are_validated(self):
        with self.assertRaises(ValueError):
            evaluate_walk_forward(evidence(hypotheses_tested=0), policy())
        with self.assertRaises(ValueError):
            evaluate_walk_forward(evidence(hypothesis_family_sha256="bad"), policy())
        with self.assertRaises(ValueError):
            evaluate_walk_forward(evidence(cost_model_id=" "), policy())
        with self.assertRaises(ValueError):
            evaluate_walk_forward(evidence(risk_policy_id="Bad Policy"), policy())
        with self.assertRaises(ValueError):
            evaluate_walk_forward(evidence(test_plan_id=" "), policy())

    def test_sign_test_is_computed_from_net_trade_returns(self):
        result = evaluate_walk_forward(evidence(), policy())
        self.assertEqual(result.sign_test.test_id, "exact_binomial_sign_v1")
        self.assertEqual(result.sign_test.observations, 6)
        self.assertEqual(result.sign_test.wins, 6)
        self.assertEqual(result.sign_test.losses, 0)
        self.assertEqual(result.sign_test.ties, 0)
        self.assertEqual(result.sign_test.p_value, Decimal("0.015625"))

    def test_sign_test_treats_zero_returns_as_ties(self):
        zero = trade(10, gross="15", fee="5", spread="4", slippage="3", impact="3")
        altered = fold("f1", "trend", 10, (zero, trade(10, sequence=1), trade(10, sequence=2)))
        result = evaluate_walk_forward(evidence((altered, fold("f2", "range", 20))), policy())
        self.assertEqual(result.sign_test.ties, 1)
        self.assertEqual(result.sign_test.observations, 5)

    def test_familywise_alpha_boundary_is_compared_exactly(self):
        exact = evaluate_walk_forward(evidence(), policy(familywise_alpha=Decimal("0.015625")))
        below = evaluate_walk_forward(evidence(), policy(familywise_alpha=Decimal("0.015624")))
        self.assertTrue(exact.accepted)
        self.assertFalse(below.accepted)
        self.assertIn("MULTIPLE_TEST_ADJUSTED_P_VALUE_ABOVE_ALPHA", below.failure_reasons)

    def test_invalid_familywise_alpha_is_rejected(self):
        with self.assertRaises(ValueError):
            evaluate_walk_forward(evidence(), policy(familywise_alpha=Decimal("1")))

    def test_authority_flags_remain_false_even_when_research_gate_passes(self):
        result = evaluate_walk_forward(evidence(), policy())
        self.assertTrue(result.accepted)
        self.assertFalse(result.paper_eligible)
        self.assertFalse(result.execution_authorized)

    def test_required_fields_and_tuples_are_enforced(self):
        with self.assertRaises(ValueError):
            evaluate_walk_forward(evidence(dataset_sha256=""), policy())
        with self.assertRaises(TypeError):
            evaluate_walk_forward(
                replace(evidence(), folds=[fold("f1", "trend", 10)]),
                policy(),
            )


if __name__ == "__main__":
    unittest.main()
