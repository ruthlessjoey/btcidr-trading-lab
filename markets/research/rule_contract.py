"""Typed, offline rule-to-parameter binding for preregistered research.

This module compiles declarative rule references plus frozen parameter bytes
into a deterministic plan. Feature IDs and units are checked against the
immutable OHLCV feature catalog before a plan can be emitted. It does not
calculate indicators, generate signals, evaluate market data, optimize
thresholds, or authorize PAPER/LIVE execution.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json
import math
import re

from .parameter_bytes import verify_parameter_bytes
from .portfolio_allocator import SUPPORTED_STRATEGIES
from .feature_calculations import FEATURE_CATALOG

_ID_RE = re.compile(r"[a-z0-9][a-z0-9._-]{2,63}\Z")
_ALLOWED_OPERATORS = frozenset({"gt", "gte", "lt", "lte", "eq", "ne"})
_ALLOWED_GROUP_MODES = frozenset({"all", "any"})
_PARAMETER_SCHEMA_VERSION = 1


@dataclass(frozen=True)
class RuleCondition:
    feature_id: str
    operator: str
    parameter_key: str
    unit: str


@dataclass(frozen=True)
class RuleGroup:
    mode: str
    conditions: tuple[RuleCondition, ...]


@dataclass(frozen=True)
class StrategyRuleSet:
    strategy_id: str
    schema_version: int
    entry: RuleGroup
    exit: RuleGroup
    invalidation: RuleGroup


@dataclass(frozen=True)
class CompiledRulePlan:
    strategy_id: str
    schema_version: int
    parameter_sha256: str
    rule_plan_sha256: str
    canonical_plan_json: str
    referenced_parameter_keys: tuple[str, ...]
    execution_authorized: bool = False
    paper_eligible: bool = False


def _identifier(value: object, field: str) -> str:
    if not isinstance(value, str) or _ID_RE.fullmatch(value) is None:
        raise ValueError(f"{field} must be a lowercase stable identifier")
    return value


def _validate_group(group: object, field: str) -> tuple[RuleCondition, ...]:
    if not isinstance(group, RuleGroup):
        raise TypeError(f"{field} must be RuleGroup")
    if not isinstance(group.mode, str) or group.mode not in _ALLOWED_GROUP_MODES:
        raise ValueError(f"{field}.mode must be 'all' or 'any'")
    if not isinstance(group.conditions, tuple) or not group.conditions:
        raise ValueError(f"{field}.conditions must be a non-empty tuple")
    normalized = []
    seen = set()
    for condition in group.conditions:
        if not isinstance(condition, RuleCondition):
            raise TypeError(f"{field} conditions must be RuleCondition")
        feature = _identifier(condition.feature_id, f"{field}.feature_id")
        key = _identifier(condition.parameter_key, f"{field}.parameter_key")
        unit = _identifier(condition.unit, f"{field}.unit")
        definition = FEATURE_CATALOG.get(feature)
        if definition is None:
            raise ValueError(f"{field}.feature_id is not in authoritative feature catalog")
        if definition.unit != unit:
            raise ValueError(f"{field} feature unit mismatch: does not match feature catalog for {feature}")
        if not isinstance(condition.operator, str) or condition.operator not in _ALLOWED_OPERATORS:
            raise ValueError(f"{field}.operator is unsupported")
        identity = (feature, condition.operator, key, unit)
        if identity in seen:
            raise ValueError(f"{field} contains duplicate conditions")
        seen.add(identity)
        normalized.append(RuleCondition(feature, condition.operator, key, unit))
    return tuple(sorted(normalized, key=lambda item: (
        item.feature_id, item.operator, item.parameter_key, item.unit
    )))


def _parameter_document(parameter_bytes: bytes, expected_sha256: str) -> tuple[str, dict[str, tuple[Decimal, str]]]:
    verified = verify_parameter_bytes(parameter_bytes, expected_sha256)
    try:
        payload = json.loads(parameter_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        raise ValueError("parameter document must be valid canonical JSON") from exc
    if set(payload) != {"schema_version", "parameters"}:
        raise ValueError("parameter document must contain exactly schema_version and parameters")
    version = payload["schema_version"]
    if isinstance(version, bool) or not isinstance(version, int) or version != _PARAMETER_SCHEMA_VERSION:
        raise ValueError("unsupported parameter document schema_version")
    raw_parameters = payload["parameters"]
    if not isinstance(raw_parameters, dict) or not raw_parameters:
        raise ValueError("parameters must be a non-empty object")
    parameters: dict[str, tuple[Decimal, str]] = {}
    for key, entry in raw_parameters.items():
        _identifier(key, "parameter key")
        if not isinstance(entry, dict) or set(entry) != {"value", "unit"}:
            raise ValueError(f"parameter {key} must contain exactly value and unit")
        value = entry["value"]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"parameter {key} value must be a JSON number")
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError(f"parameter {key} value must be finite")
        try:
            decimal_value = Decimal(str(value))
        except (InvalidOperation, ValueError) as exc:
            raise ValueError(f"parameter {key} value must be finite") from exc
        if not decimal_value.is_finite():
            raise ValueError(f"parameter {key} value must be finite")
        unit = _identifier(entry["unit"], f"parameter {key} unit")
        parameters[key] = (decimal_value, unit)
    return verified.sha256, parameters


def compile_rule_plan(
    rule_set: StrategyRuleSet,
    parameter_bytes: bytes,
    expected_parameter_sha256: str,
) -> CompiledRulePlan:
    """Bind a typed rule AST to exact frozen parameter bytes without execution."""
    if not isinstance(rule_set, StrategyRuleSet):
        raise TypeError("rule_set must be StrategyRuleSet")
    if rule_set.strategy_id not in SUPPORTED_STRATEGIES:
        raise ValueError("unsupported strategy_id")
    if isinstance(rule_set.schema_version, bool) or not isinstance(rule_set.schema_version, int) or rule_set.schema_version != 1:
        raise ValueError("unsupported rule schema_version")

    groups = {
        "entry": _validate_group(rule_set.entry, "entry"),
        "exit": _validate_group(rule_set.exit, "exit"),
        "invalidation": _validate_group(rule_set.invalidation, "invalidation"),
    }
    parameter_sha, parameters = _parameter_document(parameter_bytes, expected_parameter_sha256)

    plan_groups: dict[str, dict[str, object]] = {}
    referenced = set()
    for group_name, group in groups.items():
        bound_conditions = []
        for condition in group:
            if condition.parameter_key not in parameters:
                raise ValueError(f"unbound parameter key: {condition.parameter_key}")
            value, parameter_unit = parameters[condition.parameter_key]
            if parameter_unit != condition.unit:
                raise ValueError(f"unit mismatch for parameter key: {condition.parameter_key}")
            referenced.add(condition.parameter_key)
            bound_conditions.append({
                "feature_id": condition.feature_id,
                "operator": condition.operator,
                "parameter_key": condition.parameter_key,
                "value": str(value),
                "unit": condition.unit,
            })
        plan_groups[group_name] = {
            "mode": getattr(rule_set, group_name).mode,
            "conditions": bound_conditions,
        }

    if referenced != set(parameters):
        raise ValueError("parameter document contains unreferenced parameter keys")

    plan = {
        "schema_version": 1,
        "strategy_id": rule_set.strategy_id,
        "parameter_sha256": parameter_sha,
        "groups": plan_groups,
    }
    canonical = json.dumps(plan, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    plan_digest = sha256(canonical.encode("utf-8")).hexdigest()
    return CompiledRulePlan(
        strategy_id=rule_set.strategy_id,
        schema_version=1,
        parameter_sha256=parameter_sha,
        rule_plan_sha256=plan_digest,
        canonical_plan_json=canonical,
        referenced_parameter_keys=tuple(sorted(referenced)),
    )
