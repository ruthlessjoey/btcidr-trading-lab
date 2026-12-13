"""Fail-closed binding between preregistered hypotheses and OOS evidence.

This offline contract verifies that an evaluation references one exact member of
one complete, frozen hypothesis family. It does not authenticate rights, data,
statistical tests, or reviewer identities and grants no execution authority.
"""
from __future__ import annotations

from dataclasses import dataclass

from .strategy_hypotheses import (
    HypothesisFamily,
    canonical_hypothesis_sha256,
    validate_hypothesis_family,
)
from .walk_forward import WalkForwardEvidence


@dataclass(frozen=True)
class ResearchEvidenceBinding:
    family_id: str
    family_sha256: str
    hypotheses_tested: int
    hypothesis_sha256: str
    strategy_id: str
    parameter_sha256: str
    cost_model_id: str
    cost_model_sha256: str
    risk_policy_id: str
    source_rights_evidence_id: str
    test_plan_id: str


def bind_walk_forward_evidence(
    family: HypothesisFamily,
    evidence: WalkForwardEvidence,
) -> ResearchEvidenceBinding:
    """Require OOS evidence to identify one exact preregistered family member."""
    if not isinstance(evidence, WalkForwardEvidence):
        raise TypeError("evidence must be WalkForwardEvidence")

    validated = validate_hypothesis_family(family)
    if evidence.hypothesis_family_sha256 != validated.family_sha256:
        raise ValueError("evidence family digest does not match the supplied preregistered family")
    if evidence.hypotheses_tested != validated.hypotheses_tested:
        raise ValueError("evidence hypothesis count does not match the complete preregistered family")

    matches = [
        item for item in family.hypotheses
        if canonical_hypothesis_sha256(item) == evidence.hypothesis_sha256
    ]
    if len(matches) != 1:
        raise ValueError("evidence hypothesis digest must identify exactly one family member")

    hypothesis = matches[0]
    comparisons = (
        ("strategy_id", evidence.strategy_id, hypothesis.strategy_id),
        ("parameter_sha256", evidence.parameter_sha256, hypothesis.parameter_sha256),
        ("source_rights_evidence_id", evidence.source_rights_evidence_id, hypothesis.source_rights_evidence_id),
        ("cost_model_id", evidence.cost_model_id, hypothesis.cost_model_id),
        ("cost_model_sha256", evidence.cost_model_sha256, hypothesis.cost_model_sha256),
        ("risk_policy_id", evidence.risk_policy_id, hypothesis.risk_policy_id),
        ("test_plan_id", evidence.test_plan_id, hypothesis.test_plan_id),
    )
    for field, actual, expected in comparisons:
        if actual != expected:
            raise ValueError(f"evidence {field} does not match the preregistered hypothesis")

    return ResearchEvidenceBinding(
        family_id=validated.family_id,
        family_sha256=validated.family_sha256,
        hypotheses_tested=validated.hypotheses_tested,
        hypothesis_sha256=evidence.hypothesis_sha256,
        strategy_id=hypothesis.strategy_id,
        parameter_sha256=hypothesis.parameter_sha256,
        cost_model_id=hypothesis.cost_model_id,
        cost_model_sha256=hypothesis.cost_model_sha256,
        risk_policy_id=hypothesis.risk_policy_id,
        source_rights_evidence_id=hypothesis.source_rights_evidence_id,
        test_plan_id=hypothesis.test_plan_id,
    )
