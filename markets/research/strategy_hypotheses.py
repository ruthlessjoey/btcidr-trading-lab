"""Offline preregistration schema for the six isolated research strategy families.

No signal generation, parameter search, data access, persistence, or execution.
The registry produces deterministic hashes for a fully declared hypothesis
family so downstream research can bind evaluation evidence to frozen rules.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
import json
import re

from .portfolio_allocator import SUPPORTED_STRATEGIES
from .cost_model import COST_MODEL_SHA256


_HASH_RE = re.compile(r"[0-9a-f]{64}\Z")
_ID_RE = re.compile(r"[a-z0-9][a-z0-9._-]{2,63}\Z")


@dataclass(frozen=True)
class StrategyHypothesis:
    strategy_id: str
    hypothesis_id: str
    version: int
    market_scope: str
    timeframe_seconds: int
    max_holding_seconds: int
    cooldown_seconds: int
    entry_conditions: tuple[str, ...]
    exit_conditions: tuple[str, ...]
    invalidation_conditions: tuple[str, ...]
    parameter_sha256: str
    cost_model_id: str
    risk_policy_id: str
    source_rights_evidence_id: str
    registered_at_utc: datetime
    evaluation_started_at_utc: datetime
    test_plan_id: str
    cost_model_sha256: str = COST_MODEL_SHA256


@dataclass(frozen=True)
class HypothesisFamily:
    family_id: str
    declared_total_hypotheses: int
    hypotheses: tuple[StrategyHypothesis, ...]


@dataclass(frozen=True)
class ValidatedHypothesisFamily:
    family_id: str
    hypotheses_tested: int
    family_sha256: str
    hypothesis_sha256s: tuple[str, ...]


def _utc(value: object, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)


def _nonempty(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} is required")
    if value != value.strip():
        raise ValueError(f"{field} must not have surrounding whitespace")
    return value


def _identifier(value: object, field: str) -> str:
    result = _nonempty(value, field)
    if _ID_RE.fullmatch(result) is None:
        raise ValueError(f"{field} must be a lowercase stable identifier")
    return result


def _positive_int(value: object, field: str, allow_zero: bool = False) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{field} must be an integer")
    if value < (0 if allow_zero else 1):
        raise ValueError(f"{field} must be {'nonnegative' if allow_zero else 'positive'}")
    return value


def _conditions(values: object, field: str) -> tuple[str, ...]:
    if not isinstance(values, tuple) or not values:
        raise ValueError(f"{field} must be a non-empty tuple")
    normalized = tuple(_nonempty(value, field) for value in values)
    if len(set(normalized)) != len(normalized):
        raise ValueError(f"{field} must not contain duplicates")
    return normalized


def _hypothesis_payload(item: StrategyHypothesis) -> dict[str, object]:
    registered = _utc(item.registered_at_utc, "registered_at_utc")
    evaluation = _utc(item.evaluation_started_at_utc, "evaluation_started_at_utc")
    if registered >= evaluation:
        raise ValueError("hypothesis must be registered before evaluation starts")
    return {
        "strategy_id": item.strategy_id,
        "hypothesis_id": item.hypothesis_id,
        "version": item.version,
        "market_scope": item.market_scope,
        "timeframe_seconds": item.timeframe_seconds,
        "max_holding_seconds": item.max_holding_seconds,
        "cooldown_seconds": item.cooldown_seconds,
        "entry_conditions": list(item.entry_conditions),
        "exit_conditions": list(item.exit_conditions),
        "invalidation_conditions": list(item.invalidation_conditions),
        "parameter_sha256": item.parameter_sha256,
        "cost_model_id": item.cost_model_id,
        "cost_model_sha256": item.cost_model_sha256,
        "risk_policy_id": item.risk_policy_id,
        "source_rights_evidence_id": item.source_rights_evidence_id,
        "registered_at_utc": registered.isoformat(),
        "evaluation_started_at_utc": evaluation.isoformat(),
        "test_plan_id": item.test_plan_id,
    }


def _validate_hypothesis(item: object) -> dict[str, object]:
    if not isinstance(item, StrategyHypothesis):
        raise TypeError("every family member must be StrategyHypothesis")
    if item.strategy_id not in SUPPORTED_STRATEGIES:
        raise ValueError("unsupported strategy_id")
    _identifier(item.hypothesis_id, "hypothesis_id")
    _positive_int(item.version, "version")
    _nonempty(item.market_scope, "market_scope")
    _positive_int(item.timeframe_seconds, "timeframe_seconds")
    _positive_int(item.max_holding_seconds, "max_holding_seconds")
    _positive_int(item.cooldown_seconds, "cooldown_seconds", allow_zero=True)
    _conditions(item.entry_conditions, "entry_conditions")
    _conditions(item.exit_conditions, "exit_conditions")
    _conditions(item.invalidation_conditions, "invalidation_conditions")
    if not isinstance(item.parameter_sha256, str) or _HASH_RE.fullmatch(item.parameter_sha256) is None:
        raise ValueError("parameter_sha256 must be a lowercase SHA-256 digest")
    _identifier(item.cost_model_id, "cost_model_id")
    if item.cost_model_id != "round_trip_costs_v1" or item.cost_model_sha256 != COST_MODEL_SHA256:
        raise ValueError("cost model identity and digest must match the registered implementation")
    _identifier(item.risk_policy_id, "risk_policy_id")
    _nonempty(item.source_rights_evidence_id, "source_rights_evidence_id")
    _identifier(item.test_plan_id, "test_plan_id")
    return _hypothesis_payload(item)



def canonical_hypothesis_sha256(item: StrategyHypothesis) -> str:
    """Return the canonical digest for one validated hypothesis declaration."""
    payload = _validate_hypothesis(item)
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return sha256(encoded.encode("utf-8")).hexdigest()

def validate_hypothesis_family(family: HypothesisFamily) -> ValidatedHypothesisFamily:
    """Validate a complete frozen hypothesis family and return its canonical digest."""
    if not isinstance(family, HypothesisFamily):
        raise TypeError("family must be HypothesisFamily")
    family_id = _identifier(family.family_id, "family_id")
    declared = _positive_int(family.declared_total_hypotheses, "declared_total_hypotheses")
    if not isinstance(family.hypotheses, tuple):
        raise TypeError("hypotheses must be a tuple")
    if not family.hypotheses:
        raise ValueError("hypotheses must be non-empty")
    if declared != len(family.hypotheses):
        raise ValueError("declared_total_hypotheses must equal the complete supplied family size")

    payloads = [_validate_hypothesis(item) for item in family.hypotheses]
    ids = [str(payload["hypothesis_id"]) for payload in payloads]
    if len(set(ids)) != len(ids):
        raise ValueError("hypothesis_id values must be unique within a family")

    test_plans = {payload["test_plan_id"] for payload in payloads}
    evaluation_starts = {payload["evaluation_started_at_utc"] for payload in payloads}
    if len(test_plans) != 1:
        raise ValueError("all hypotheses in a family must share one test_plan_id")
    if len(evaluation_starts) != 1:
        raise ValueError("all hypotheses in a family must share one evaluation start")

    payloads.sort(key=lambda payload: str(payload["hypothesis_id"]))
    encoded_hypotheses = [
        json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
        for payload in payloads
    ]
    hypothesis_hashes = tuple(
        sha256(encoded.encode("utf-8")).hexdigest() for encoded in encoded_hypotheses
    )
    family_payload = {
        "family_id": family_id,
        "declared_total_hypotheses": declared,
        "hypothesis_sha256s": list(hypothesis_hashes),
        "test_plan_id": next(iter(test_plans)),
        "evaluation_started_at_utc": next(iter(evaluation_starts)),
    }
    family_encoded = json.dumps(
        family_payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    )
    family_hash = sha256(family_encoded.encode("utf-8")).hexdigest()
    return ValidatedHypothesisFamily(
        family_id=family_id,
        hypotheses_tested=declared,
        family_sha256=family_hash,
        hypothesis_sha256s=hypothesis_hashes,
    )
