from __future__ import annotations

import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from markets.research.cost_model import COST_MODEL_SHA256
from markets.research.research_binding import bind_walk_forward_evidence
from markets.research.strategy_hypotheses import (
    HypothesisFamily,
    StrategyHypothesis,
    canonical_hypothesis_sha256,
    validate_hypothesis_family,
)
from markets.research.walk_forward import WalkForwardEvidence

UTC = timezone.utc
REGISTERED = datetime(2026, 1, 1, tzinfo=UTC)
EVALUATION = REGISTERED + timedelta(days=1)
HASH = "a" * 64


def hypothesis(**changes):
    item = StrategyHypothesis(
        strategy_id="volume_ignition",
        hypothesis_id="volume-a",
        version=1,
        market_scope="solana_spot_long_only",
        timeframe_seconds=300,
        max_holding_seconds=3600,
        cooldown_seconds=60,
        entry_conditions=("frozen volume condition",),
        exit_conditions=("frozen exit condition",),
        invalidation_conditions=("frozen invalidation condition",),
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


def family(item=None):
    selected = item or hypothesis()
    return HypothesisFamily(
        family_id="volume-family-v1",
        declared_total_hypotheses=1,
        hypotheses=(selected,),
    )


def evidence(selected=None, **changes):
    item = selected or hypothesis()
    result = WalkForwardEvidence(
        strategy_id=item.strategy_id,
        hypothesis_sha256=canonical_hypothesis_sha256(item),
        parameter_sha256=item.parameter_sha256,
        dataset_sha256="b" * 64,
        source_rights_evidence_id=item.source_rights_evidence_id,
        cost_model_id=item.cost_model_id,
        cost_model_sha256=item.cost_model_sha256,
        risk_policy_id=item.risk_policy_id,
        test_plan_id=item.test_plan_id,
        hypothesis_family_sha256=validate_hypothesis_family(family(item)).family_sha256,
        hypotheses_tested=1,
        folds=(),
    )
    return replace(result, **changes)


class ResearchBindingTests(unittest.TestCase):
    def test_exact_registered_hypothesis_binds(self):
        item = hypothesis()
        result = bind_walk_forward_evidence(family(item), evidence(item))
        self.assertEqual(result.hypothesis_sha256, canonical_hypothesis_sha256(item))
        self.assertEqual(result.family_id, "volume-family-v1")
        self.assertEqual(result.hypotheses_tested, 1)
        self.assertEqual(result.cost_model_id, item.cost_model_id)
        self.assertEqual(result.cost_model_sha256, item.cost_model_sha256)
        self.assertEqual(result.risk_policy_id, item.risk_policy_id)
        self.assertFalse(hasattr(result, "paper_eligible"))
        self.assertFalse(hasattr(result, "execution_authorized"))

    def test_unregistered_hypothesis_digest_is_rejected(self):
        with self.assertRaises(ValueError):
            bind_walk_forward_evidence(family(), evidence(hypothesis_sha256="c" * 64))

    def test_family_digest_mismatch_is_rejected(self):
        with self.assertRaises(ValueError):
            bind_walk_forward_evidence(family(), evidence(hypothesis_family_sha256="c" * 64))

    def test_declared_family_count_mismatch_is_rejected(self):
        with self.assertRaises(ValueError):
            bind_walk_forward_evidence(family(), evidence(hypotheses_tested=2))

    def test_strategy_mismatch_is_rejected(self):
        with self.assertRaises(ValueError):
            bind_walk_forward_evidence(family(), evidence(strategy_id="breakout_retest"))

    def test_parameter_digest_mismatch_is_rejected(self):
        with self.assertRaises(ValueError):
            bind_walk_forward_evidence(family(), evidence(parameter_sha256="c" * 64))

    def test_rights_evidence_reference_mismatch_is_rejected(self):
        with self.assertRaises(ValueError):
            bind_walk_forward_evidence(family(), evidence(source_rights_evidence_id="other-rights-record"))

    def test_cost_model_digest_mismatch_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "cost_model_sha256"):
            bind_walk_forward_evidence(family(), evidence(cost_model_sha256="c" * 64))

    def test_cost_model_mismatch_is_rejected(self):
        with self.assertRaises(ValueError):
            bind_walk_forward_evidence(family(), evidence(cost_model_id="alternate_cost_v1"))

    def test_risk_policy_mismatch_is_rejected(self):
        with self.assertRaises(ValueError):
            bind_walk_forward_evidence(family(), evidence(risk_policy_id="alternate_risk_v1"))

    def test_test_plan_mismatch_is_rejected(self):
        with self.assertRaises(ValueError):
            bind_walk_forward_evidence(family(), evidence(test_plan_id="alternate_plan_v1"))

    def test_changed_family_cannot_reuse_old_evidence(self):
        original = hypothesis()
        old_evidence = evidence(original)
        changed = hypothesis(entry_conditions=("different frozen entry",))
        with self.assertRaises(ValueError):
            bind_walk_forward_evidence(family(changed), old_evidence)

    def test_wrong_evidence_type_is_rejected(self):
        with self.assertRaises(TypeError):
            bind_walk_forward_evidence(family(), object())


if __name__ == "__main__":
    unittest.main()
