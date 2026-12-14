"""Six deterministic, versioned seed rule templates for offline research.

Thresholds are transparent research starting points, not tuned parameters,
investment recommendations, or evidence of an edge. Every compiled plan
remains PAPER-ineligible and execution-disabled.
"""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import json
from types import MappingProxyType

from .rule_contract import (
    CompiledRulePlan,
    RuleCondition,
    RuleGroup,
    StrategyRuleSet,
    compile_rule_plan,
)
from .portfolio_allocator import SUPPORTED_STRATEGIES


@dataclass(frozen=True)
class StrategyTemplate:
    strategy_id: str
    version: int
    description: str
    rule_set: StrategyRuleSet
    parameter_bytes: bytes
    parameter_sha256: str
    compiled_plan: CompiledRulePlan


# Each tuple is (feature_id, operator, parameter_key, threshold, unit).
# Thresholds are deliberately explicit and immutable within template v1.
_TEMPLATE_SPECS = MappingProxyType({
    "launch_stabilization": {
        "description": "Volume recovery with strong candle close and trend context.",
        "entry_mode": "all",
        "entry": (
            ("volume_ratio_bps_20", "gte", "volume_floor", 15000, "ratio_bps"),
            ("close_location_bps_1", "gte", "close_location_floor", 6500, "bps"),
            ("sma_gap_bps_20", "gte", "trend_floor", 0, "bps"),
        ),
        "exit_mode": "any",
        "exit": (
            ("close_return_bps_1", "lte", "return_exit", -75, "bps"),
            ("close_location_bps_1", "lte", "weak_close_exit", 2500, "bps"),
        ),
        "invalidation_mode": "any",
        "invalidation": (
            ("atr_bps_14", "gte", "atr_ceiling", 600, "bps"),
            ("realized_volatility_bps_20", "gte", "volatility_ceiling", 300, "bps"),
        ),
    },
    "volume_ignition": {
        "description": "Relative-volume expansion confirmed by positive return and strong close.",
        "entry_mode": "all",
        "entry": (
            ("volume_ratio_bps_20", "gte", "volume_floor", 20000, "ratio_bps"),
            ("close_return_bps_1", "gte", "return_floor", 50, "bps"),
            ("close_location_bps_1", "gte", "close_location_floor", 7000, "bps"),
        ),
        "exit_mode": "any",
        "exit": (
            ("close_return_bps_1", "lte", "return_exit", -50, "bps"),
            ("volume_ratio_bps_20", "lte", "volume_collapse_exit", 8000, "ratio_bps"),
        ),
        "invalidation_mode": "any",
        "invalidation": (
            ("atr_bps_14", "gte", "atr_ceiling", 800, "bps"),
            ("realized_volatility_bps_20", "gte", "volatility_ceiling", 400, "bps"),
        ),
    },
    "breakout_retest": {
        "description": "Positive trend context, a strong close, and a shallow retest.",
        "entry_mode": "all",
        "entry": (
            ("sma_gap_bps_20", "gte", "trend_floor", 75, "bps"),
            ("close_location_bps_1", "gte", "close_location_floor", 7500, "bps"),
            ("close_return_bps_1", "gte", "retest_floor", -20, "bps"),
        ),
        "exit_mode": "any",
        "exit": (
            ("close_return_bps_1", "lte", "return_exit", -60, "bps"),
            ("sma_gap_bps_20", "lte", "trend_failure_exit", 0, "bps"),
        ),
        "invalidation_mode": "any",
        "invalidation": (
            ("atr_bps_14", "gte", "atr_ceiling", 700, "bps"),
            ("close_location_bps_1", "lte", "weak_close_floor", 2000, "bps"),
        ),
    },
    "trend_continuation": {
        "description": "Positive moving-average gap, positive return, and normal-to-strong volume.",
        "entry_mode": "all",
        "entry": (
            ("sma_gap_bps_20", "gte", "trend_floor", 50, "bps"),
            ("close_return_bps_1", "gte", "return_floor", 25, "bps"),
            ("volume_ratio_bps_20", "gte", "volume_floor", 10000, "ratio_bps"),
        ),
        "exit_mode": "any",
        "exit": (
            ("close_return_bps_1", "lte", "return_exit", -50, "bps"),
            ("sma_gap_bps_20", "lte", "trend_failure_exit", 0, "bps"),
        ),
        "invalidation_mode": "any",
        "invalidation": (
            ("realized_volatility_bps_20", "gte", "volatility_ceiling", 350, "bps"),
            ("atr_bps_14", "gte", "atr_ceiling", 600, "bps"),
        ),
    },
    "volatility_expansion": {
        "description": "Volatility and volume expansion with positive directional confirmation.",
        "entry_mode": "all",
        "entry": (
            ("atr_bps_14", "gte", "atr_floor", 250, "bps"),
            ("realized_volatility_bps_20", "gte", "realized_vol_floor", 150, "bps"),
            ("volume_ratio_bps_20", "gte", "volume_floor", 15000, "ratio_bps"),
            ("close_return_bps_1", "gte", "return_floor", 25, "bps"),
        ),
        "exit_mode": "any",
        "exit": (
            ("close_return_bps_1", "lte", "return_exit", -75, "bps"),
            ("close_location_bps_1", "lte", "weak_close_exit", 2500, "bps"),
        ),
        "invalidation_mode": "any",
        "invalidation": (
            ("realized_volatility_bps_20", "gte", "volatility_ceiling", 600, "bps"),
            ("atr_bps_14", "gte", "atr_ceiling", 1000, "bps"),
        ),
    },
    "pullback_continuation": {
        "description": "Positive trend context with a controlled negative-to-flat pullback.",
        "entry_mode": "all",
        "entry": (
            ("sma_gap_bps_20", "gte", "trend_floor", 50, "bps"),
            ("close_return_bps_1", "gt", "pullback_floor", -50, "bps"),
            ("close_return_bps_1", "lt", "pullback_ceiling", 0, "bps"),
            ("volume_ratio_bps_20", "gte", "volume_floor", 8000, "ratio_bps"),
        ),
        "exit_mode": "any",
        "exit": (
            ("close_return_bps_1", "lte", "return_exit", -75, "bps"),
            ("sma_gap_bps_20", "lte", "trend_failure_exit", 0, "bps"),
        ),
        "invalidation_mode": "any",
        "invalidation": (
            ("atr_bps_14", "gte", "atr_ceiling", 700, "bps"),
            ("close_location_bps_1", "lte", "weak_close_floor", 1500, "bps"),
        ),
    },
})


def _build_group(mode: str, rows: tuple[tuple[object, ...], ...]) -> tuple[RuleGroup, dict[str, dict[str, object]]]:
    conditions = []
    parameters: dict[str, dict[str, object]] = {}
    for feature_id, operator, key, value, unit in rows:
        conditions.append(RuleCondition(feature_id, operator, key, unit))
        parameters[key] = {"value": value, "unit": unit}
    return RuleGroup(mode, tuple(conditions)), parameters


def compile_strategy_template(strategy_id: str) -> StrategyTemplate:
    """Build a deterministic frozen rule plan for one supported strategy family."""
    if not isinstance(strategy_id, str) or strategy_id not in SUPPORTED_STRATEGIES:
        raise ValueError("unsupported strategy_id")
    spec = _TEMPLATE_SPECS.get(strategy_id)
    if spec is None:
        raise ValueError("strategy has no reviewed v1 template")
    entry, entry_params = _build_group(spec["entry_mode"], spec["entry"])
    exit_group, exit_params = _build_group(spec["exit_mode"], spec["exit"])
    invalidation, invalidation_params = _build_group(spec["invalidation_mode"], spec["invalidation"])
    parameters = {**entry_params, **exit_params, **invalidation_params}
    parameter_bytes = json.dumps(
        {"schema_version": 1, "parameters": parameters},
        sort_keys=True, separators=(",", ":"), ensure_ascii=True,
    ).encode("utf-8")
    parameter_sha256 = sha256(parameter_bytes).hexdigest()
    rule_set = StrategyRuleSet(
        strategy_id=strategy_id,
        schema_version=1,
        entry=entry,
        exit=exit_group,
        invalidation=invalidation,
    )
    compiled = compile_rule_plan(rule_set, parameter_bytes, parameter_sha256)
    return StrategyTemplate(
        strategy_id=strategy_id,
        version=1,
        description=str(spec["description"]),
        rule_set=rule_set,
        parameter_bytes=parameter_bytes,
        parameter_sha256=parameter_sha256,
        compiled_plan=compiled,
    )


def compile_all_strategy_templates() -> tuple[StrategyTemplate, ...]:
    """Compile every supported strategy family in stable ID order."""
    if set(_TEMPLATE_SPECS) != set(SUPPORTED_STRATEGIES):
        raise RuntimeError("v1 strategy template registry does not cover the supported strategy set exactly")
    return tuple(compile_strategy_template(item) for item in sorted(SUPPORTED_STRATEGIES))
