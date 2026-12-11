"""Versioned deterministic aggregation of explicit round-trip trade costs.

This model does not estimate exchange fees, spread, slippage or market impact.
It only validates and adds four caller-supplied round-trip cost components.
Those inputs still require independent market/provider provenance.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, localcontext
from hashlib import sha256
import json


@dataclass(frozen=True)
class CostModelSpec:
    model_id: str
    schema_version: int
    component_fields: tuple[str, ...]
    aggregation: str
    unit: str
    input_scope: str
    estimation_scope: str
    decimal_precision: int
    max_significant_digits: int
    max_abs_exponent: int


@dataclass(frozen=True)
class CostModelResult:
    model_id: str
    model_sha256: str
    gross_return_bps: Decimal
    fee_cost_bps: Decimal
    spread_cost_bps: Decimal
    slippage_cost_bps: Decimal
    market_impact_cost_bps: Decimal
    total_cost_bps: Decimal
    net_return_bps: Decimal

    def to_dict(self) -> dict[str, str]:
        return {
            "model_id": self.model_id,
            "model_sha256": self.model_sha256,
            "gross_return_bps": str(self.gross_return_bps),
            "fee_cost_bps": str(self.fee_cost_bps),
            "spread_cost_bps": str(self.spread_cost_bps),
            "slippage_cost_bps": str(self.slippage_cost_bps),
            "market_impact_cost_bps": str(self.market_impact_cost_bps),
            "total_cost_bps": str(self.total_cost_bps),
            "net_return_bps": str(self.net_return_bps),
        }


ROUND_TRIP_COST_MODEL_V1 = CostModelSpec(
    model_id="round_trip_costs_v1",
    schema_version=1,
    component_fields=(
        "fee_cost_bps",
        "spread_cost_bps",
        "slippage_cost_bps",
        "market_impact_cost_bps",
    ),
    aggregation="sum",
    unit="bps",
    input_scope="each component is an explicit total round-trip cost per trade",
    estimation_scope="aggregation only; no component estimation or provenance verification",
    decimal_precision=256,
    max_significant_digits=64,
    max_abs_exponent=64,
)


def _canonical_spec(spec: CostModelSpec) -> str:
    return json.dumps({
        "model_id": spec.model_id,
        "schema_version": spec.schema_version,
        "component_fields": list(spec.component_fields),
        "aggregation": spec.aggregation,
        "unit": spec.unit,
        "input_scope": spec.input_scope,
        "estimation_scope": spec.estimation_scope,
        "decimal_precision": spec.decimal_precision,
        "max_significant_digits": spec.max_significant_digits,
        "max_abs_exponent": spec.max_abs_exponent,
    }, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


COST_MODEL_SHA256 = sha256(
    _canonical_spec(ROUND_TRIP_COST_MODEL_V1).encode("utf-8")
).hexdigest()


def require_supported_cost_model(model_id: object) -> CostModelSpec:
    """Resolve the one reviewed cost aggregation model; reject arbitrary IDs."""
    if model_id != ROUND_TRIP_COST_MODEL_V1.model_id:
        raise ValueError(f"unsupported cost_model_id: {model_id}")
    return ROUND_TRIP_COST_MODEL_V1


def _decimal(value: object, field: str) -> Decimal:
    if isinstance(value, bool):
        raise ValueError(f"{field} must not be boolean")
    try:
        result = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be a finite decimal") from exc
    if not result.is_finite():
        raise ValueError(f"{field} must be a finite decimal")
    parts = result.as_tuple()
    if len(parts.digits) > ROUND_TRIP_COST_MODEL_V1.max_significant_digits:
        raise ValueError(f"{field} exceeds the cost model significant-digit limit")
    if abs(parts.exponent) > ROUND_TRIP_COST_MODEL_V1.max_abs_exponent:
        raise ValueError(f"{field} exceeds the cost model exponent limit")
    if result and abs(result.adjusted()) > ROUND_TRIP_COST_MODEL_V1.max_abs_exponent:
        raise ValueError(f"{field} exceeds the cost model magnitude limit")
    return result


def calculate_trade_costs(
    gross_return_bps: object,
    fee_cost_bps: object,
    spread_cost_bps: object,
    slippage_cost_bps: object,
    market_impact_cost_bps: object,
) -> CostModelResult:
    """Validate explicit round-trip cost inputs and calculate gross less their sum."""
    gross = _decimal(gross_return_bps, "gross_return_bps")
    fee = _decimal(fee_cost_bps, "fee_cost_bps")
    spread = _decimal(spread_cost_bps, "spread_cost_bps")
    slippage = _decimal(slippage_cost_bps, "slippage_cost_bps")
    impact = _decimal(market_impact_cost_bps, "market_impact_cost_bps")
    if min(fee, spread, slippage, impact) < 0:
        raise ValueError("trading cost inputs must be nonnegative")
    with localcontext() as context:
        context.prec = ROUND_TRIP_COST_MODEL_V1.decimal_precision
        total = fee + spread + slippage + impact
        net = gross - total
    if net <= Decimal("-10000"):
        raise ValueError("net trade return must be greater than -10000 bps")
    return CostModelResult(
        model_id=ROUND_TRIP_COST_MODEL_V1.model_id,
        model_sha256=COST_MODEL_SHA256,
        gross_return_bps=gross,
        fee_cost_bps=fee,
        spread_cost_bps=spread,
        slippage_cost_bps=slippage,
        market_impact_cost_bps=impact,
        total_cost_bps=total,
        net_return_bps=net,
    )
