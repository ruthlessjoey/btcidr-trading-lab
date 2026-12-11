from __future__ import annotations

import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone

from markets.research.cost_model import COST_MODEL_SHA256
from markets.research.strategy_hypotheses import (
    HypothesisFamily,
    StrategyHypothesis,
    validate_hypothesis_family,
)

UTC = timezone.utc
REGISTERED = datetime(2026, 1, 1, tzinfo=UTC)
EVALUATION = REGISTERED + timedelta(days=1)
HASH = "a" * 64


def hypothesis(hypothesis_id="volume-a", **changes):
    item = StrategyHypothesis(
        strategy_id="volume_ignition",
        hypothesis_id=hypothesis_id,
        version=1,
        market_scope="solana_spot_long_only",
        timeframe_seconds=300,
        max_holding_seconds=3600,
        cooldown_seconds=60,
        entry_conditions=("5m volume exceeds frozen threshold", "buyers exceed sellers"),
        exit_conditions=("net target reached", "time exit"),
        invalidation_conditions=("liquidity floor breached", "mint authority risk changes"),
        parameter_sha256=HASH,
        cost_model_id="round_trip_costs_v1",
        cost_model_sha256=COST_MODEL_SHA256,
        risk_policy_id="paper_risk_v1",
        source_rights_evidence_id="rights-record-001",
        registered_at_utc=REGISTERED,
        evaluation_started_at_utc=EVALUATION,
        test_plan_id="walk_forward_plan_v1",
    )
    return replace(item, **changes)


def family(items=None, **changes):
    result = HypothesisFamily(
        family_id="volume-family-v1",
        declared_total_hypotheses=len(items) if items is not None else 2,
        hypotheses=tuple(items if items is not None else (
            hypothesis("volume-a"),
            hypothesis("volume-b", strategy_id="launch_stabilization"),
        )),
    )
    return replace(result, **changes)


class StrategyHypothesisTests(unittest.TestCase):
    def test_hypothesis_is_bound_to_registered_cost_model_digest(self):
        item = hypothesis()
        self.assertEqual(item.cost_model_sha256, COST_MODEL_SHA256)
        changed = replace(item, cost_model_sha256="b" * 64)
        with self.assertRaisesRegex(ValueError, "cost model identity and digest"):
            validate_hypothesis_family(family((changed,)))

    def test_complete_family_returns_stable_digest(self):
        first = validate_hypothesis_family(family())
        second = validate_hypothesis_family(family())
        self.assertEqual(first, second)
        self.assertEqual(first.hypotheses_tested, 2)
        self.assertEqual(len(first.family_sha256), 64)
        self.assertEqual(len(first.hypothesis_sha256s), 2)

    def test_family_digest_is_independent_of_input_order(self):
        a = hypothesis("volume-a")
        b = hypothesis("volume-b", strategy_id="launch_stabilization")
        self.assertEqual(
            validate_hypothesis_family(family((a, b))).family_sha256,
            validate_hypothesis_family(family((b, a))).family_sha256,
        )

    def test_change_to_rule_changes_digest(self):
        original = validate_hypothesis_family(family())
        changed = hypothesis("volume-a", entry_conditions=("different frozen rule",))
        changed_family = family((changed, hypothesis("volume-b", strategy_id="launch_stabilization")))
        self.assertNotEqual(original.family_sha256, validate_hypothesis_family(changed_family).family_sha256)

    def test_declared_family_size_must_be_complete(self):
        with self.assertRaises(ValueError):
            validate_hypothesis_family(family(declared_total_hypotheses=3))

    def test_duplicate_hypothesis_ids_are_rejected(self):
        with self.assertRaises(ValueError):
            validate_hypothesis_family(family((hypothesis("same-id"), hypothesis("same-id", strategy_id="launch_stabilization"))))

    def test_all_hypotheses_must_share_test_plan(self):
        second = hypothesis("volume-b", test_plan_id="different_plan")
        with self.assertRaises(ValueError):
            validate_hypothesis_family(family((hypothesis("volume-a"), second)))

    def test_all_hypotheses_must_share_evaluation_start(self):
        second = hypothesis("volume-b", evaluation_started_at_utc=EVALUATION + timedelta(seconds=1))
        with self.assertRaises(ValueError):
            validate_hypothesis_family(family((hypothesis("volume-a"), second)))

    def test_registration_must_precede_evaluation(self):
        item = hypothesis(registered_at_utc=EVALUATION, evaluation_started_at_utc=EVALUATION)
        with self.assertRaises(ValueError):
            validate_hypothesis_family(family((item, hypothesis("volume-b", strategy_id="launch_stabilization"))))

    def test_every_hypothesis_needs_entry_exit_and_invalidation_rules(self):
        for field in ("entry_conditions", "exit_conditions", "invalidation_conditions"):
            with self.subTest(field=field):
                item = hypothesis(**{field: ()})
                with self.assertRaises(ValueError):
                    validate_hypothesis_family(family((item, hypothesis("volume-b", strategy_id="launch_stabilization"))))

    def test_parameter_hash_must_be_canonical_sha256(self):
        item = hypothesis(parameter_sha256="not-a-hash")
        with self.assertRaises(ValueError):
            validate_hypothesis_family(family((item, hypothesis("volume-b", strategy_id="launch_stabilization"))))

    def test_unsupported_strategy_is_rejected(self):
        item = hypothesis(strategy_id="martingale")
        with self.assertRaises(ValueError):
            validate_hypothesis_family(family((item, hypothesis("volume-b", strategy_id="launch_stabilization"))))

    def test_boolean_or_zero_duration_is_rejected(self):
        with self.assertRaises(ValueError):
            validate_hypothesis_family(family((hypothesis(timeframe_seconds=True), hypothesis("volume-b", strategy_id="launch_stabilization"))))
        with self.assertRaises(ValueError):
            validate_hypothesis_family(family((hypothesis(max_holding_seconds=0), hypothesis("volume-b", strategy_id="launch_stabilization"))))

    def test_zero_cooldown_is_allowed(self):
        result = validate_hypothesis_family(family((hypothesis(cooldown_seconds=0),)))
        self.assertEqual(result.hypotheses_tested, 1)

    def test_timezone_naive_registration_is_rejected(self):
        item = hypothesis(registered_at_utc=datetime(2026, 1, 1))
        with self.assertRaises(ValueError):
            validate_hypothesis_family(family((item, hypothesis("volume-b", strategy_id="launch_stabilization"))))

    def test_family_and_hypothesis_identifiers_are_validated(self):
        with self.assertRaises(ValueError):
            validate_hypothesis_family(family(family_id="Bad Family"))
        with self.assertRaises(ValueError):
            validate_hypothesis_family(family((hypothesis("X"),)))

    def test_non_tuple_family_is_rejected(self):
        with self.assertRaises(TypeError):
            validate_hypothesis_family(replace(family(), hypotheses=[hypothesis()]))

    def test_family_result_does_not_grant_execution_authority(self):
        result = validate_hypothesis_family(family())
        self.assertTrue(result.family_sha256)
        self.assertFalse(hasattr(result, "paper_eligible"))
        self.assertFalse(hasattr(result, "execution_authorized"))


if __name__ == "__main__":
    unittest.main()
