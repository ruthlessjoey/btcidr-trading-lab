"""Deterministic long-only OHLCV research simulator.

Signals are evaluated only after a candle closes and entries/exits use the
following candle open. Protective stop/target checks use each subsequent
candle's OHLC range. If both barriers are touched in one candle, the stop is
assumed first. This conservative convention does not model queue position,
partial fills, latency, or market impact; callers must supply explicit
round-trip cost assumptions. Research output never grants PAPER/LIVE authority.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal, InvalidOperation, localcontext
from typing import Optional

from ..candles import Candle, utc_datetime
from .cost_model import calculate_trade_costs
from .feature_calculations import FEATURE_CATALOG, FeatureCalculationError
from .rule_evaluator import evaluate_compiled_rule_plan_from_candles
from .walk_forward import TradeRecord


class SimulationError(ValueError):
    """Input data or policy is invalid for deterministic simulation."""


@dataclass(frozen=True)
class SimulationCostAssumptions:
    """Caller-supplied round-trip costs; these are assumptions, not live quotes."""
    fee_cost_bps: Decimal
    spread_cost_bps: Decimal
    slippage_cost_bps: Decimal
    market_impact_cost_bps: Decimal
    assumption_id: str


@dataclass(frozen=True)
class SimulationPolicy:
    stop_loss_bps: Decimal
    take_profit_bps: Decimal
    max_holding_bars: int
    cooldown_bars: int


@dataclass(frozen=True)
class SimulatedTrade:
    trade: TradeRecord
    entry_price: Decimal
    exit_price: Decimal
    gross_return_bps: Decimal
    net_return_bps: Decimal
    exit_reason: str
    entry_bar_index: int
    exit_bar_index: int


@dataclass(frozen=True)
class OpenPosition:
    entry_at_utc: object
    entry_price: Decimal
    entry_bar_index: int
    stop_price: Decimal
    target_price: Decimal


@dataclass(frozen=True)
class SimulationResult:
    trades: tuple[SimulatedTrade, ...]
    open_position: Optional[OpenPosition]
    pending_entry: bool
    pending_exit: bool
    bars_processed: int
    warmup_bars: int
    cost_assumption_id: str
    paper_eligible: bool = False
    execution_authorized: bool = False


def _decimal(value: object, field: str) -> Decimal:
    if isinstance(value, bool):
        raise SimulationError(f"{field} must not be boolean")
    try:
        result = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise SimulationError(f"{field} must be a finite decimal") from exc
    if not result.is_finite():
        raise SimulationError(f"{field} must be a finite decimal")
    return result


def _validate_policy(policy: SimulationPolicy) -> tuple[Decimal, Decimal]:
    if not isinstance(policy, SimulationPolicy):
        raise TypeError("policy must be SimulationPolicy")
    stop = _decimal(policy.stop_loss_bps, "stop_loss_bps")
    target = _decimal(policy.take_profit_bps, "take_profit_bps")
    if not 0 < stop < 10000:
        raise SimulationError("stop_loss_bps must be in (0, 10000)")
    if target <= 0:
        raise SimulationError("take_profit_bps must be positive")
    if isinstance(policy.max_holding_bars, bool) or not isinstance(policy.max_holding_bars, int) or policy.max_holding_bars < 1:
        raise SimulationError("max_holding_bars must be a positive integer")
    if isinstance(policy.cooldown_bars, bool) or not isinstance(policy.cooldown_bars, int) or policy.cooldown_bars < 0:
        raise SimulationError("cooldown_bars must be a nonnegative integer")
    return stop, target


def _validate_costs(costs: SimulationCostAssumptions) -> tuple[Decimal, Decimal, Decimal, Decimal]:
    if not isinstance(costs, SimulationCostAssumptions):
        raise TypeError("costs must be SimulationCostAssumptions")
    if not isinstance(costs.assumption_id, str) or not costs.assumption_id.strip():
        raise SimulationError("cost assumption_id is required")
    values = tuple(
        _decimal(getattr(costs, name), name)
        for name in ("fee_cost_bps", "spread_cost_bps", "slippage_cost_bps", "market_impact_cost_bps")
    )
    if any(value < 0 for value in values):
        raise SimulationError("round-trip cost assumptions must be nonnegative")
    return values


def _price(value: object, field: str) -> Decimal:
    result = _decimal(value, field)
    if result <= 0:
        raise SimulationError(f"{field} must be positive")
    return result


def _close_time(candle: Candle, timeframe_s: int):
    return utc_datetime(candle.open_time_s + timeframe_s)


def simulate_compiled_plan(
    compiled_plan: object,
    candles: tuple[Candle, ...] | list[Candle],
    policy: SimulationPolicy,
    costs: SimulationCostAssumptions,
) -> SimulationResult:
    """Simulate one frozen rule plan over contiguous, already-admitted OHLCV candles.

    The function does not fetch/admit data, fit parameters, select markets,
    persist results, place orders, or authorize execution. Use only data whose
    source rights and point-in-time integrity have been established upstream.
    """
    stop_bps, target_bps = _validate_policy(policy)
    fee_bps, spread_bps, slippage_bps, impact_bps = _validate_costs(costs)
    if isinstance(candles, (str, bytes)) or not isinstance(candles, (tuple, list)):
        raise TypeError("candles must be a tuple or list")
    if len(candles) < 2:
        raise SimulationError("at least two candles are required")
    if any(not isinstance(item, Candle) for item in candles):
        raise TypeError("every input must be a validated Candle")
    intervals = [
        candles[index].open_time_s - candles[index - 1].open_time_s
        for index in range(1, len(candles))
    ]
    if any(delta <= 0 for delta in intervals) or len(set(intervals)) != 1:
        raise SimulationError("candles must be strictly increasing and evenly spaced")
    timeframe_s = intervals[0]
    max_warmup = max(item.required_candles for item in FEATURE_CATALOG.values())

    with localcontext() as context:
        context.prec = 40
        trades: list[SimulatedTrade] = []
        position: Optional[OpenPosition] = None
        pending_entry = False
        pending_exit_reason: Optional[str] = None
        cooldown_until_index = -1
        entered_this_bar = False

        for index, candle in enumerate(candles):
            entered_this_bar = False
            closed_this_bar = False

            # A close-based exit is filled no earlier than the next candle open.
            if position is not None and pending_exit_reason is not None:
                exit_price = _price(candle.open, "scheduled exit open")
                exit_time = utc_datetime(candle.open_time_s)
                entry_time = position.entry_at_utc
                gross = (exit_price / position.entry_price - 1) * Decimal(10000)
                validated = calculate_trade_costs(gross, fee_bps, spread_bps, slippage_bps, impact_bps)
                trade = TradeRecord(
                    entry_at_utc=entry_time,
                    exit_at_utc=exit_time,
                    gross_return_bps=gross,
                    fee_cost_bps=fee_bps,
                    spread_cost_bps=spread_bps,
                    slippage_cost_bps=slippage_bps,
                    market_impact_cost_bps=impact_bps,
                )
                trades.append(SimulatedTrade(
                    trade, position.entry_price, exit_price, gross,
                    validated.net_return_bps, pending_exit_reason,
                    position.entry_bar_index, index,
                ))
                position = None
                pending_exit_reason = None
                pending_entry = False
                cooldown_until_index = index + policy.cooldown_bars
                closed_this_bar = True

            # A signal from the preceding close enters at this bar's open.
            if position is None and pending_entry and not closed_this_bar and index > cooldown_until_index:
                entry_price = _price(candle.open, "entry open")
                position = OpenPosition(
                    entry_at_utc=utc_datetime(candle.open_time_s),
                    entry_price=entry_price,
                    entry_bar_index=index,
                    stop_price=entry_price * (Decimal(1) - stop_bps / Decimal(10000)),
                    target_price=entry_price * (Decimal(1) + target_bps / Decimal(10000)),
                )
                pending_entry = False
                entered_this_bar = True

            if position is not None:
                open_price = _price(candle.open, "candle open")
                high = _price(candle.high, "candle high")
                low = _price(candle.low, "candle low")
                exit_price: Optional[Decimal] = None
                exit_reason: Optional[str] = None

                # Gap-through stop exits at the worse opening price.
                if open_price <= position.stop_price:
                    exit_price, exit_reason = open_price, "STOP_GAP"
                # A target already crossed at the open is conservatively filled at target.
                elif open_price >= position.target_price:
                    exit_price, exit_reason = position.target_price, "TAKE_PROFIT_GAP"
                # If both barriers trade inside one candle, assume the adverse stop first.
                elif low <= position.stop_price:
                    exit_price, exit_reason = position.stop_price, "STOP_LOSS"
                elif high >= position.target_price:
                    exit_price, exit_reason = position.target_price, "TAKE_PROFIT"

                if exit_price is not None:
                    exit_time = _close_time(candle, timeframe_s)
                    gross = (exit_price / position.entry_price - 1) * Decimal(10000)
                    validated = calculate_trade_costs(gross, fee_bps, spread_bps, slippage_bps, impact_bps)
                    trade = TradeRecord(
                        entry_at_utc=position.entry_at_utc,
                        exit_at_utc=exit_time,
                        gross_return_bps=gross,
                        fee_cost_bps=fee_bps,
                        spread_cost_bps=spread_bps,
                        slippage_cost_bps=slippage_bps,
                        market_impact_cost_bps=impact_bps,
                    )
                    trades.append(SimulatedTrade(
                        trade, position.entry_price, exit_price, gross,
                        validated.net_return_bps, exit_reason,
                        position.entry_bar_index, index,
                    ))
                    position = None
                    pending_exit_reason = None
                    cooldown_until_index = index + policy.cooldown_bars
                    closed_this_bar = True

            # No close-based signals are evaluated before the full feature warmup.
            if index + 1 < max_warmup or closed_this_bar:
                continue

            try:
                evaluation = evaluate_compiled_rule_plan_from_candles(compiled_plan, candles[: index + 1])
            except FeatureCalculationError:
                # Undefined features must never create an entry. If already
                # exposed, schedule a conservative exit at the next open.
                if position is not None:
                    pending_exit_reason = "FEATURE_DATA_ERROR"
                else:
                    pending_entry = False
                continue

            if position is not None:
                held_bars = index - position.entry_bar_index + 1
                if evaluation.invalidation_satisfied:
                    pending_exit_reason = "INVALIDATION"
                elif evaluation.exit_satisfied:
                    pending_exit_reason = "RULE_EXIT"
                elif held_bars >= policy.max_holding_bars:
                    pending_exit_reason = "MAX_HOLD"
            elif not pending_entry and not entered_this_bar and index > cooldown_until_index:
                if evaluation.entry_satisfied:
                    pending_entry = True

        return SimulationResult(
            trades=tuple(trades),
            open_position=position,
            pending_entry=pending_entry,
            pending_exit=pending_exit_reason is not None,
            bars_processed=len(candles),
            warmup_bars=max_warmup,
            cost_assumption_id=costs.assumption_id,
        )
