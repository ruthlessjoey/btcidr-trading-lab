"""Offline walk-forward evaluation for supplied, point-in-time trade records.

This module does not fetch data, generate signals, optimize parameters, persist
results, or place orders. It evaluates caller-supplied out-of-sample trades and
always returns paper_eligible=False and execution_authorized=False. Passing its
research gates is not evidence of future profitability or authority to trade.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Optional
import re

from .portfolio_allocator import SUPPORTED_STRATEGIES
from .statistical_test import SignTestResult, compute_exact_sign_test
from .cost_model import COST_MODEL_SHA256, calculate_trade_costs, require_supported_cost_model


@dataclass(frozen=True)
class TradeRecord:
    """One completed long-only spot trade, with explicit round-trip costs."""

    entry_at_utc: datetime
    exit_at_utc: datetime
    gross_return_bps: Decimal
    fee_cost_bps: Decimal
    spread_cost_bps: Decimal
    slippage_cost_bps: Decimal
    market_impact_cost_bps: Decimal


@dataclass(frozen=True)
class WalkForwardFold:
    """One chronological training/OOS split and its OOS-only closed trades."""

    name: str
    regime: str
    train_start_utc: datetime
    train_end_utc: datetime
    oos_start_utc: datetime
    oos_end_utc: datetime
    embargo_seconds: int
    trades: tuple[TradeRecord, ...]


@dataclass(frozen=True)
class WalkForwardEvidence:
    """Hashes and fold records supplied by a separately governed data process."""

    strategy_id: str
    hypothesis_sha256: str
    parameter_sha256: str
    dataset_sha256: str
    source_rights_evidence_id: str
    cost_model_id: str
    risk_policy_id: str
    test_plan_id: str
    hypothesis_family_sha256: str
    hypotheses_tested: int
    folds: tuple[WalkForwardFold, ...]
    cost_model_sha256: str = COST_MODEL_SHA256


@dataclass(frozen=True)
class WalkForwardPolicy:
    """Explicit acceptance limits; no hidden profitability thresholds."""

    min_oos_folds: int
    min_trades_per_fold: int
    min_total_oos_trades: int
    familywise_alpha: Decimal
    required_regimes: tuple[str, ...]
    min_win_rate: Decimal
    min_net_expectancy_bps: Decimal
    max_drawdown_pct: Decimal
    max_worst_trade_loss_bps: Decimal
    min_profit_factor: Optional[Decimal]


@dataclass(frozen=True)
class FoldMetrics:
    fold_name: str
    regime: str
    trade_count: int
    win_count: int
    loss_count: int
    gross_expectancy_bps: Decimal
    average_cost_bps: Decimal
    net_expectancy_bps: Decimal
    win_rate: Decimal
    profit_factor: Optional[Decimal]
    max_drawdown_pct: Decimal
    worst_trade_net_bps: Decimal
    passed: bool
    failure_reasons: tuple[str, ...]


@dataclass(frozen=True)
class WalkForwardResult:
    fold_metrics: tuple[FoldMetrics, ...]
    observed_regimes: tuple[str, ...]
    accepted: bool
    failure_reasons: tuple[str, ...]
    total_oos_trades: int
    sign_test: SignTestResult
    bonferroni_adjusted_p_value: Decimal
    hypotheses_tested: int
    cost_model_id: str
    cost_model_sha256: str
    paper_eligible: bool = False
    execution_authorized: bool = False


def _decimal(value: object, field: str) -> Decimal:
    if isinstance(value, bool):
        raise ValueError(f"{field} must not be boolean")
    try:
        result = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be a finite decimal") from exc
    if not result.is_finite():
        raise ValueError(f"{field} must be a finite decimal")
    return result


def _utc(value: object, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)


def _sha256(value: object, field: str) -> None:
    if not isinstance(value, str) or re.fullmatch(r"[0-9a-f]{64}", value) is None:
        raise ValueError(f"{field} must be a lowercase SHA-256 hex digest")


def _identifier(value: object, field: str) -> None:
    if not isinstance(value, str) or re.fullmatch(r"[a-z0-9][a-z0-9._-]{2,63}", value) is None:
        raise ValueError(f"{field} must be a lowercase stable identifier")


def _validate_policy(policy: WalkForwardPolicy) -> None:
    if not isinstance(policy, WalkForwardPolicy):
        raise TypeError("policy must be WalkForwardPolicy")
    for field in ("min_oos_folds", "min_trades_per_fold", "min_total_oos_trades"):
        value = getattr(policy, field)
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError(f"{field} must be a positive integer")
    win_rate = _decimal(policy.min_win_rate, "min_win_rate")
    if not 0 <= win_rate <= 1:
        raise ValueError("min_win_rate must be between 0 and 1")
    if _decimal(policy.min_net_expectancy_bps, "min_net_expectancy_bps") < 0:
        raise ValueError("min_net_expectancy_bps must be nonnegative")
    drawdown = _decimal(policy.max_drawdown_pct, "max_drawdown_pct")
    if not 0 < drawdown <= 100:
        raise ValueError("max_drawdown_pct must be in (0, 100]")
    alpha = _decimal(policy.familywise_alpha, "familywise_alpha")
    if not 0 < alpha < 1:
        raise ValueError("familywise_alpha must be between 0 and 1 exclusively")
    if _decimal(policy.max_worst_trade_loss_bps, "max_worst_trade_loss_bps") < 0:
        raise ValueError("max_worst_trade_loss_bps must be nonnegative")
    if policy.min_profit_factor is not None and _decimal(policy.min_profit_factor, "min_profit_factor") <= 0:
        raise ValueError("min_profit_factor must be positive when configured")
    if not isinstance(policy.required_regimes, tuple):
        raise TypeError("required_regimes must be a tuple")
    if any(not isinstance(x, str) or not x.strip() for x in policy.required_regimes):
        raise ValueError("required_regimes must contain non-empty strings")
    if len(set(policy.required_regimes)) != len(policy.required_regimes):
        raise ValueError("required_regimes must not contain duplicates")


def _validate_evidence(evidence: WalkForwardEvidence) -> None:
    if not isinstance(evidence, WalkForwardEvidence):
        raise TypeError("evidence must be WalkForwardEvidence")
    if not isinstance(evidence.strategy_id, str) or evidence.strategy_id not in SUPPORTED_STRATEGIES:
        raise ValueError("unsupported strategy_id")
    _sha256(evidence.hypothesis_sha256, "hypothesis_sha256")
    _sha256(evidence.parameter_sha256, "parameter_sha256")
    _sha256(evidence.dataset_sha256, "dataset_sha256")
    if not isinstance(evidence.source_rights_evidence_id, str) or not evidence.source_rights_evidence_id.strip():
        raise ValueError("source_rights_evidence_id is required")
    _identifier(evidence.cost_model_id, "cost_model_id")
    require_supported_cost_model(evidence.cost_model_id)
    _sha256(evidence.cost_model_sha256, "cost_model_sha256")
    if evidence.cost_model_sha256 != COST_MODEL_SHA256:
        raise ValueError("cost_model_sha256 does not match the registered cost model")
    _identifier(evidence.risk_policy_id, "risk_policy_id")
    _identifier(evidence.test_plan_id, "test_plan_id")
    _sha256(evidence.hypothesis_family_sha256, "hypothesis_family_sha256")
    if isinstance(evidence.hypotheses_tested, bool) or not isinstance(evidence.hypotheses_tested, int) or evidence.hypotheses_tested < 1:
        raise ValueError("hypotheses_tested must be a positive integer")
    if not isinstance(evidence.folds, tuple):
        raise TypeError("folds must be a tuple")
    if not evidence.folds:
        raise ValueError("at least one OOS fold is required")


def _fold_metrics(fold: WalkForwardFold, policy: WalkForwardPolicy) -> FoldMetrics:
    if not isinstance(fold, WalkForwardFold):
        raise TypeError("every fold must be WalkForwardFold")
    if not isinstance(fold.name, str) or not fold.name.strip():
        raise ValueError("fold name is required")
    if not isinstance(fold.regime, str) or not fold.regime.strip():
        raise ValueError("fold regime is required")
    if isinstance(fold.embargo_seconds, bool) or not isinstance(fold.embargo_seconds, int) or fold.embargo_seconds < 0:
        raise ValueError("embargo_seconds must be a nonnegative integer")
    if not isinstance(fold.trades, tuple):
        raise TypeError("fold trades must be a tuple")

    train_start = _utc(fold.train_start_utc, "train_start_utc")
    train_end = _utc(fold.train_end_utc, "train_end_utc")
    oos_start = _utc(fold.oos_start_utc, "oos_start_utc")
    oos_end = _utc(fold.oos_end_utc, "oos_end_utc")
    if not train_start < train_end:
        raise ValueError("training interval must be positive")
    if not oos_start < oos_end:
        raise ValueError("OOS interval must be positive")
    if train_end + timedelta(seconds=fold.embargo_seconds) >= oos_start:
        raise ValueError("training interval and embargo must end before OOS begins")
    if not fold.trades:
        raise ValueError("each OOS fold must contain trades")

    net_returns: list[Decimal] = []
    gross_returns: list[Decimal] = []
    costs: list[Decimal] = []
    previous_exit: Optional[datetime] = None
    for trade in fold.trades:
        if not isinstance(trade, TradeRecord):
            raise TypeError("every trade must be TradeRecord")
        entry = _utc(trade.entry_at_utc, "entry_at_utc")
        exit_ = _utc(trade.exit_at_utc, "exit_at_utc")
        if not entry < exit_:
            raise ValueError("trade entry must precede exit")
        if entry < oos_start or exit_ > oos_end:
            raise ValueError("trade must be wholly contained in its OOS interval")
        if previous_exit is not None and entry < previous_exit:
            raise ValueError("trades must be chronological and non-overlapping within a fold")
        previous_exit = exit_
        cost_result = calculate_trade_costs(
            trade.gross_return_bps,
            trade.fee_cost_bps,
            trade.spread_cost_bps,
            trade.slippage_cost_bps,
            trade.market_impact_cost_bps,
        )
        gross = cost_result.gross_return_bps
        total_cost = cost_result.total_cost_bps
        net = cost_result.net_return_bps
        gross_returns.append(gross)
        costs.append(total_cost)
        net_returns.append(net)

    count = len(net_returns)
    wins = sum(value > 0 for value in net_returns)
    losses = sum(value < 0 for value in net_returns)
    gross_expectancy = sum(gross_returns, Decimal("0")) / count
    average_cost = sum(costs, Decimal("0")) / count
    net_expectancy = sum(net_returns, Decimal("0")) / count
    win_rate = Decimal(wins) / count
    gross_profit = sum((x for x in net_returns if x > 0), Decimal("0"))
    gross_loss = abs(sum((x for x in net_returns if x < 0), Decimal("0")))
    profit_factor = gross_profit / gross_loss if gross_loss > 0 else None

    equity = Decimal("1")
    peak = equity
    max_drawdown = Decimal("0")
    for value in net_returns:
        equity *= Decimal("1") + value / Decimal("10000")
        peak = max(peak, equity)
        if peak > 0:
            max_drawdown = max(max_drawdown, (peak - equity) / peak * Decimal("100"))
    worst = min(net_returns)

    failures: list[str] = []
    if count < policy.min_trades_per_fold:
        failures.append("INSUFFICIENT_OOS_TRADES")
    if win_rate < _decimal(policy.min_win_rate, "min_win_rate"):
        failures.append("WIN_RATE_BELOW_FLOOR")
    if net_expectancy < _decimal(policy.min_net_expectancy_bps, "min_net_expectancy_bps"):
        failures.append("NET_EXPECTANCY_BELOW_FLOOR")
    if max_drawdown > _decimal(policy.max_drawdown_pct, "max_drawdown_pct"):
        failures.append("MAX_DRAWDOWN_EXCEEDED")
    if worst < -_decimal(policy.max_worst_trade_loss_bps, "max_worst_trade_loss_bps"):
        failures.append("WORST_TRADE_LOSS_EXCEEDED")
    if policy.min_profit_factor is not None:
        if profit_factor is None or profit_factor < _decimal(policy.min_profit_factor, "min_profit_factor"):
            failures.append("PROFIT_FACTOR_BELOW_FLOOR_OR_UNDEFINED")

    return FoldMetrics(
        fold_name=fold.name,
        regime=fold.regime,
        trade_count=count,
        win_count=wins,
        loss_count=losses,
        gross_expectancy_bps=gross_expectancy,
        average_cost_bps=average_cost,
        net_expectancy_bps=net_expectancy,
        win_rate=win_rate,
        profit_factor=profit_factor,
        max_drawdown_pct=max_drawdown,
        worst_trade_net_bps=worst,
        passed=not failures,
        failure_reasons=tuple(failures),
    )


def evaluate_walk_forward(
    evidence: WalkForwardEvidence,
    policy: WalkForwardPolicy,
) -> WalkForwardResult:
    """Evaluate precomputed OOS trades; never infer performance from synthetic data."""
    _validate_policy(policy)
    _validate_evidence(evidence)

    metrics: list[FoldMetrics] = []
    seen_names: set[str] = set()
    previous_oos_end: Optional[datetime] = None
    for fold in evidence.folds:
        if not isinstance(fold, WalkForwardFold):
            raise TypeError("every fold must be WalkForwardFold")
        if fold.name in seen_names:
            raise ValueError("fold names must be unique")
        seen_names.add(fold.name)
        oos_start = _utc(fold.oos_start_utc, "oos_start_utc")
        oos_end = _utc(fold.oos_end_utc, "oos_end_utc")
        if previous_oos_end is not None and oos_start < previous_oos_end:
            raise ValueError("OOS fold intervals must be chronological and non-overlapping")
        previous_oos_end = oos_end
        metrics.append(_fold_metrics(fold, policy))

    observed = tuple(sorted({item.regime for item in metrics}))
    total_trades = sum(item.trade_count for item in metrics)
    net_returns = tuple(
        calculate_trade_costs(
            trade.gross_return_bps,
            trade.fee_cost_bps,
            trade.spread_cost_bps,
            trade.slippage_cost_bps,
            trade.market_impact_cost_bps,
        ).net_return_bps
        for fold in evidence.folds
        for trade in fold.trades
    )
    sign_test = compute_exact_sign_test(net_returns)
    adjusted_p = min(Decimal("1"), sign_test.p_value * evidence.hypotheses_tested)
    alpha = _decimal(policy.familywise_alpha, "familywise_alpha")
    alpha_numerator, alpha_denominator = alpha.as_integer_ratio()
    adjusted_exceeds_alpha = (
        sign_test.p_value_numerator * evidence.hypotheses_tested * alpha_denominator
        > alpha_numerator * sign_test.p_value_denominator
    )
    failures: list[str] = []
    if total_trades < policy.min_total_oos_trades:
        failures.append("INSUFFICIENT_TOTAL_OOS_TRADES")
    if adjusted_exceeds_alpha:
        failures.append("MULTIPLE_TEST_ADJUSTED_P_VALUE_ABOVE_ALPHA")
    if len(metrics) < policy.min_oos_folds:
        failures.append("INSUFFICIENT_OOS_FOLDS")
    missing_regimes = sorted(set(policy.required_regimes) - set(observed))
    if missing_regimes:
        failures.append("REQUIRED_REGIME_MISSING:" + ",".join(missing_regimes))
    for item in metrics:
        if not item.passed:
            failures.append(f"FOLD_FAILED:{item.fold_name}:{','.join(item.failure_reasons)}")

    return WalkForwardResult(
        fold_metrics=tuple(metrics),
        observed_regimes=observed,
        accepted=not failures,
        failure_reasons=tuple(failures),
        total_oos_trades=total_trades,
        sign_test=sign_test,
        bonferroni_adjusted_p_value=adjusted_p,
        hypotheses_tested=evidence.hypotheses_tested,
        cost_model_id=evidence.cost_model_id,
        cost_model_sha256=COST_MODEL_SHA256,
        paper_eligible=False,
        execution_authorized=False,
    )
