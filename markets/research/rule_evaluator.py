"""Pure evaluation of a hash-pinned typed research rule plan.

This module consumes calculated feature values and a canonical plan. It returns
only entry/exit/invalidation booleans; it never emits BUY/SELL, places orders,
fetches data, persists state, or authorizes PAPER/LIVE execution.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json
import re
from typing import Sequence

from .feature_calculations import FEATURE_CATALOG, FeatureValue, calculate_features
from .portfolio_allocator import SUPPORTED_STRATEGIES

_SHA256_RE = re.compile(r"[0-9a-f]{64}\Z")
_ID_RE = re.compile(r"[a-z0-9][a-z0-9._-]{2,63}\Z")
_OPERATORS = frozenset({"gt", "gte", "lt", "lte", "eq", "ne"})
_GROUPS = ("entry", "exit", "invalidation")


class RuleEvaluationError(ValueError):
    """A canonical rule plan or its calculated feature inputs are invalid."""


@dataclass(frozen=True)
class ConditionEvaluation:
    group: str
    feature_id: str
    operator: str
    observed_value: Decimal
    threshold_value: Decimal
    matched: bool


@dataclass(frozen=True)
class RulePlanEvaluation:
    strategy_id: str
    rule_plan_sha256: str
    parameter_sha256: str
    basis_open_time_s: int
    basis_candle_sha256: str
    entry_satisfied: bool
    exit_satisfied: bool
    invalidation_satisfied: bool
    condition_results: tuple[ConditionEvaluation, ...]
    paper_eligible: bool = False
    execution_authorized: bool = False


def _reject_duplicate_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise RuleEvaluationError(f"duplicate JSON object key: {key}")
        result[key] = value
    return result


def _digest(value: object, field: str) -> str:
    if not isinstance(value, str) or _SHA256_RE.fullmatch(value) is None:
        raise RuleEvaluationError(f"{field} must be a lowercase SHA-256 digest")
    return value


def _decimal_text(value: object, field: str) -> Decimal:
    if not isinstance(value, str):
        raise RuleEvaluationError(f"{field} must be a decimal string")
    try:
        parsed = Decimal(value)
    except (InvalidOperation, ValueError) as exc:
        raise RuleEvaluationError(f"{field} must be a finite decimal string") from exc
    if not parsed.is_finite() or str(parsed) != value:
        raise RuleEvaluationError(f"{field} must be a finite canonical decimal string")
    return parsed


def _compare(observed: Decimal, operator: str, threshold: Decimal) -> bool:
    if operator == "gt":
        return observed > threshold
    if operator == "gte":
        return observed >= threshold
    if operator == "lt":
        return observed < threshold
    if operator == "lte":
        return observed <= threshold
    if operator == "eq":
        return observed == threshold
    if operator == "ne":
        return observed != threshold
    raise RuleEvaluationError(f"unsupported comparison operator: {operator}")


def _validate_plan(canonical_plan_json, expected_rule_plan_sha256, expected_parameter_sha256):
    if not isinstance(canonical_plan_json, str):
        raise TypeError("canonical_plan_json must be text")
    try:
        encoded = canonical_plan_json.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise RuleEvaluationError("canonical plan must be valid UTF-8") from exc
    if len(encoded) > 256 * 1024:
        raise RuleEvaluationError("canonical plan exceeds the size limit")
    expected_rule = _digest(expected_rule_plan_sha256, "expected_rule_plan_sha256")
    expected_parameter = _digest(expected_parameter_sha256, "expected_parameter_sha256")
    if sha256(encoded).hexdigest() != expected_rule:
        raise RuleEvaluationError("rule-plan digest mismatch")
    try:
        plan = json.loads(
            canonical_plan_json,
            object_pairs_hook=_reject_duplicate_keys,
            parse_constant=lambda value: (_ for _ in ()).throw(
                RuleEvaluationError(f"non-standard JSON constant: {value}")
            ),
        )
    except (json.JSONDecodeError, RecursionError) as exc:
        raise RuleEvaluationError("rule plan must be valid bounded JSON") from exc
    if not isinstance(plan, dict) or set(plan) != {
        "schema_version", "strategy_id", "parameter_sha256", "groups"
    }:
        raise RuleEvaluationError("rule plan has an unsupported root schema")
    if isinstance(plan["schema_version"], bool) or not isinstance(plan["schema_version"], int) or plan["schema_version"] != 1:
        raise RuleEvaluationError("unsupported rule plan schema_version")
    strategy_id = plan["strategy_id"]
    if not isinstance(strategy_id, str) or strategy_id not in SUPPORTED_STRATEGIES:
        raise RuleEvaluationError("unsupported strategy_id")
    parameter_sha = _digest(plan["parameter_sha256"], "parameter_sha256")
    if parameter_sha != expected_parameter:
        raise RuleEvaluationError("parameter digest does not match the preregistered digest")
    canonical = json.dumps(plan, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)
    if canonical != canonical_plan_json:
        raise RuleEvaluationError("rule plan JSON is not canonical")
    groups = plan["groups"]
    if not isinstance(groups, dict) or set(groups) != set(_GROUPS):
        raise RuleEvaluationError("rule plan must contain exactly entry, exit and invalidation groups")
    return plan, expected_rule, parameter_sha


def _validate_conditions(plan):
    normalized = {}
    required_features = set()
    for group_name in _GROUPS:
        group = plan["groups"][group_name]
        if not isinstance(group, dict) or set(group) != {"mode", "conditions"}:
            raise RuleEvaluationError(f"{group_name} group has an unsupported schema")
        mode = group["mode"]
        if not isinstance(mode, str) or mode not in {"all", "any"}:
            raise RuleEvaluationError(f"{group_name} mode must be all or any")
        conditions = group["conditions"]
        if not isinstance(conditions, list) or not conditions:
            raise RuleEvaluationError(f"{group_name} conditions must be a non-empty array")
        rows = []
        seen = set()
        for condition in conditions:
            if not isinstance(condition, dict) or set(condition) != {
                "feature_id", "operator", "parameter_key", "value", "unit"
            }:
                raise RuleEvaluationError(f"{group_name} condition has an unsupported schema")
            feature_id = condition["feature_id"]
            if not isinstance(feature_id, str) or feature_id not in FEATURE_CATALOG:
                raise RuleEvaluationError(f"unsupported feature_id: {feature_id}")
            operator = condition["operator"]
            if not isinstance(operator, str) or operator not in _OPERATORS:
                raise RuleEvaluationError(f"unsupported operator: {operator}")
            parameter_key = condition["parameter_key"]
            if not isinstance(parameter_key, str) or _ID_RE.fullmatch(parameter_key) is None:
                raise RuleEvaluationError("parameter_key must be a lowercase stable identifier")
            unit = condition["unit"]
            if not isinstance(unit, str) or unit != FEATURE_CATALOG[feature_id].unit:
                raise RuleEvaluationError(f"feature unit mismatch for {feature_id}")
            threshold = _decimal_text(condition["value"], "condition value")
            identity = (feature_id, operator, parameter_key, unit)
            if identity in seen:
                raise RuleEvaluationError(f"{group_name} contains duplicate conditions")
            seen.add(identity)
            required_features.add(feature_id)
            rows.append({
                "feature_id": feature_id,
                "operator": operator,
                "parameter_key": parameter_key,
                "unit": unit,
                "threshold": threshold,
            })
        order = [(r["feature_id"], r["operator"], r["parameter_key"], r["unit"]) for r in rows]
        if order != sorted(order):
            raise RuleEvaluationError(f"{group_name} conditions are not in canonical order")
        normalized[group_name] = {"mode": mode, "conditions": rows}
    return normalized, required_features


def _validate_features(feature_values, required):
    if isinstance(feature_values, (str, bytes)) or not isinstance(feature_values, (tuple, list)):
        raise TypeError("feature_values must be a tuple or list of FeatureValue")
    values = {}
    basis_identity = None
    for item in feature_values:
        if not isinstance(item, FeatureValue):
            raise TypeError("every feature input must be a FeatureValue")
        if not isinstance(item.feature_id, str) or item.feature_id not in FEATURE_CATALOG:
            raise RuleEvaluationError("feature input has an unsupported feature_id")
        definition = FEATURE_CATALOG[item.feature_id]
        if item.unit != definition.unit:
            raise RuleEvaluationError(f"feature input unit mismatch for {item.feature_id}")
        if isinstance(item.value, bool) or not isinstance(item.value, Decimal) or not item.value.is_finite():
            raise RuleEvaluationError(f"feature value for {item.feature_id} must be a finite Decimal")
        if isinstance(item.observations, bool) or not isinstance(item.observations, int):
            raise RuleEvaluationError(f"feature observations for {item.feature_id} must be an integer")
        if item.observations != definition.required_candles:
            raise RuleEvaluationError(f"feature observation count mismatch for {item.feature_id}")
        if isinstance(item.basis_open_time_s, bool) or not isinstance(item.basis_open_time_s, int) or item.basis_open_time_s < 0:
            raise RuleEvaluationError(f"basis candle time for {item.feature_id} must be a nonnegative integer")
        basis_hash = _digest(item.basis_candle_sha256, f"basis_candle_sha256 for {item.feature_id}")
        current_basis = (item.basis_open_time_s, basis_hash)
        if basis_identity is None:
            basis_identity = current_basis
        elif basis_identity != current_basis:
            raise RuleEvaluationError("feature inputs do not share one exact basis candle")
        if item.feature_id in values:
            raise RuleEvaluationError(f"duplicate feature input: {item.feature_id}")
        values[item.feature_id] = item.value
    if set(values) != required:
        missing = sorted(required - set(values))
        extra = sorted(set(values) - required)
        raise RuleEvaluationError(f"feature inputs do not match rule plan; missing={missing}, extra={extra}")
    return values, basis_identity


def evaluate_rule_plan(
    canonical_plan_json: str,
    expected_rule_plan_sha256: str,
    expected_parameter_sha256: str,
    feature_values: Sequence[FeatureValue],
) -> RulePlanEvaluation:
    """Evaluate a hash-pinned plan against exact catalogued feature values.

    This is a pure comparison step, not proof of the plan's author or of data
    provenance. The upstream rule compiler must first verify frozen parameter
    bytes; a separate evidence gate must establish plan and source authenticity.
    """
    plan, rule_digest, parameter_digest = _validate_plan(
        canonical_plan_json, expected_rule_plan_sha256, expected_parameter_sha256
    )
    groups, required = _validate_conditions(plan)
    observed, basis_identity = _validate_features(feature_values, required)
    results = []
    satisfied = {}
    for group_name in _GROUPS:
        group = groups[group_name]
        matches = []
        for condition in group["conditions"]:
            feature_id = condition["feature_id"]
            value = observed[feature_id]
            matched = _compare(value, condition["operator"], condition["threshold"])
            matches.append(matched)
            results.append(ConditionEvaluation(
                group=group_name,
                feature_id=feature_id,
                operator=condition["operator"],
                observed_value=value,
                threshold_value=condition["threshold"],
                matched=matched,
            ))
        satisfied[group_name] = all(matches) if group["mode"] == "all" else any(matches)
    return RulePlanEvaluation(
        strategy_id=plan["strategy_id"],
        rule_plan_sha256=rule_digest,
        parameter_sha256=parameter_digest,
        basis_open_time_s=basis_identity[0],
        basis_candle_sha256=basis_identity[1],
        entry_satisfied=satisfied["entry"],
        exit_satisfied=satisfied["exit"],
        invalidation_satisfied=satisfied["invalidation"],
        condition_results=tuple(results),
    )



def evaluate_compiled_rule_plan(compiled_plan: object, feature_values: Sequence[FeatureValue]) -> RulePlanEvaluation:
    """Evaluate the CompiledRulePlan contract without importing its compiler module.

    The caller must supply the exact compiled object returned by the upstream
    rule compiler. That compiler validates feature IDs and units against the
    immutable catalog before emitting a plan. The false authorization flags
    are checked again here; this function returns research booleans only.
    """
    required_attributes = (
        "strategy_id",
        "schema_version",
        "parameter_sha256",
        "rule_plan_sha256",
        "canonical_plan_json",
        "execution_authorized",
        "paper_eligible",
    )
    if any(not hasattr(compiled_plan, name) for name in required_attributes):
        raise TypeError("compiled_plan does not implement the CompiledRulePlan contract")
    version = compiled_plan.schema_version
    if isinstance(version, bool) or not isinstance(version, int) or version != 1:
        raise RuleEvaluationError("compiled plan schema_version is unsupported")
    if compiled_plan.execution_authorized is not False or compiled_plan.paper_eligible is not False:
        raise RuleEvaluationError("compiled plan must remain research-only and execution-disabled")
    result = evaluate_rule_plan(
        compiled_plan.canonical_plan_json,
        compiled_plan.rule_plan_sha256,
        compiled_plan.parameter_sha256,
        feature_values,
    )
    if compiled_plan.strategy_id != result.strategy_id:
        raise RuleEvaluationError("compiled plan strategy_id does not match canonical plan")
    return result



def evaluate_compiled_rule_plan_from_candles(compiled_plan: object, candles: Sequence[object]) -> RulePlanEvaluation:
    """Calculate the plan's exact feature set from validated candles, then evaluate it.

    This is an offline research orchestration helper. It accepts no provider,
    account, order, or execution interfaces and returns only the existing
    research-only rule evaluation result.
    """
    required_attributes = (
        "strategy_id",
        "schema_version",
        "parameter_sha256",
        "rule_plan_sha256",
        "canonical_plan_json",
        "execution_authorized",
        "paper_eligible",
    )
    if any(not hasattr(compiled_plan, name) for name in required_attributes):
        raise TypeError("compiled_plan does not implement the CompiledRulePlan contract")
    version = compiled_plan.schema_version
    if isinstance(version, bool) or not isinstance(version, int) or version != 1:
        raise RuleEvaluationError("compiled plan schema_version is unsupported")
    if compiled_plan.execution_authorized is not False or compiled_plan.paper_eligible is not False:
        raise RuleEvaluationError("compiled plan must remain research-only and execution-disabled")

    plan, _, _ = _validate_plan(
        compiled_plan.canonical_plan_json,
        compiled_plan.rule_plan_sha256,
        compiled_plan.parameter_sha256,
    )
    if compiled_plan.strategy_id != plan["strategy_id"]:
        raise RuleEvaluationError("compiled plan strategy_id does not match canonical plan")
    _, required_features = _validate_conditions(plan)
    feature_values = calculate_features(candles, tuple(sorted(required_features)))
    return evaluate_compiled_rule_plan(compiled_plan, feature_values)
