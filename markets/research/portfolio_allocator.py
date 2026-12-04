"""Deterministic, offline portfolio sizing proposals for research/PAPER evaluation.

This module does not submit orders, persist state, access providers, or grant
execution authority. Its outputs are sizing proposals only; production M6 remains
the sole risk authority and PAPER eligibility is always false here.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Mapping, Optional

SUPPORTED_STRATEGIES = frozenset({
    "launch_stabilization",
    "volume_ignition",
    "breakout_retest",
    "trend_continuation",
    "volatility_expansion",
    "pullback_continuation",
})


@dataclass(frozen=True)
class StrategyCandidate:
    candidate_id: str
    strategy_id: str
    correlation_group: str
    expected_net_edge_bps: Decimal
    edge_uncertainty_bps: Decimal
    requested_notional_usd: Decimal
    liquidity_cap_usd: Decimal


@dataclass(frozen=True)
class PortfolioPolicy:
    max_total_exposure_usd: Decimal
    max_position_usd: Decimal
    max_strategy_exposure_usd: Decimal
    max_correlation_group_exposure_usd: Decimal
    max_open_positions: int
    max_daily_loss_usd: Decimal
    max_drawdown_pct: Decimal
    min_conservative_net_edge_bps: Decimal


@dataclass(frozen=True)
class PortfolioState:
    total_exposure_usd: Decimal = Decimal("0")
    open_positions: int = 0
    daily_loss_usd: Decimal = Decimal("0")
    drawdown_pct: Decimal = Decimal("0")
    strategy_exposure_usd: Optional[Mapping[str, Decimal]] = None
    correlation_group_exposure_usd: Optional[Mapping[str, Decimal]] = None


@dataclass(frozen=True)
class AllocationDecision:
    candidate_id: str
    strategy_id: str
    conservative_net_edge_bps: Decimal
    proposed_notional_usd: Decimal
    reason_code: str
    execution_authorized: bool = False
    paper_eligible: bool = False


@dataclass(frozen=True)
class PortfolioAllocation:
    decisions: tuple[AllocationDecision, ...]
    total_proposed_notional_usd: Decimal
    execution_authorized: bool = False
    paper_eligible: bool = False


def _number(value: object, name: str) -> Decimal:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a finite decimal")
    try:
        result = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a finite decimal") from exc
    if not result.is_finite():
        raise ValueError(f"{name} must be a finite decimal")
    return result


def _validate_policy(policy: PortfolioPolicy) -> None:
    positive = (
        "max_total_exposure_usd", "max_position_usd",
        "max_strategy_exposure_usd", "max_correlation_group_exposure_usd",
        "max_daily_loss_usd",
    )
    for name in positive:
        if _number(getattr(policy, name), name) <= 0:
            raise ValueError(f"{name} must be positive")
    drawdown = _number(policy.max_drawdown_pct, "max_drawdown_pct")
    if not 0 < drawdown <= 100:
        raise ValueError("max_drawdown_pct must be in (0, 100]")
    if _number(policy.min_conservative_net_edge_bps, "min_conservative_net_edge_bps") < 0:
        raise ValueError("min_conservative_net_edge_bps must be nonnegative")
    if isinstance(policy.max_open_positions, bool) or not isinstance(policy.max_open_positions, int) or policy.max_open_positions < 1:
        raise ValueError("max_open_positions must be a positive integer")


def _validate_state(state: PortfolioState) -> None:
    if isinstance(state.open_positions, bool) or not isinstance(state.open_positions, int) or state.open_positions < 0:
        raise ValueError("open_positions must be a nonnegative integer")
    for name in ("total_exposure_usd", "daily_loss_usd", "drawdown_pct"):
        if _number(getattr(state, name), name) < 0:
            raise ValueError(f"{name} must be nonnegative")
    for mapping_name in ("strategy_exposure_usd", "correlation_group_exposure_usd"):
        mapping = getattr(state, mapping_name) or {}
        if not isinstance(mapping, Mapping):
            raise ValueError(f"{mapping_name} must be a mapping")
        for key, value in mapping.items():
            if not isinstance(key, str) or not key:
                raise ValueError(f"{mapping_name} keys must be non-empty strings")
            if _number(value, f"{mapping_name}[{key}]") < 0:
                raise ValueError(f"{mapping_name}[{key}] must be nonnegative")


def allocate_portfolio(
    candidates: tuple[StrategyCandidate, ...],
    policy: PortfolioPolicy,
    state: PortfolioState = PortfolioState(),
) -> PortfolioAllocation:
    """Return conservative sizing proposals; never authorize a PAPER or LIVE order."""
    _validate_policy(policy)
    _validate_state(state)
    if not isinstance(candidates, tuple):
        raise TypeError("candidates must be a tuple")
    seen_ids: set[str] = set()
    normalized = []
    for candidate in candidates:
        if not isinstance(candidate, StrategyCandidate):
            raise TypeError("every candidate must be StrategyCandidate")
        if not isinstance(candidate.candidate_id, str) or not candidate.candidate_id.strip():
            raise ValueError("candidate_id must be a non-empty string")
        if not isinstance(candidate.correlation_group, str) or not candidate.correlation_group.strip():
            raise ValueError("correlation_group must be a non-empty string")
        if not isinstance(candidate.strategy_id, str) or candidate.strategy_id not in SUPPORTED_STRATEGIES:
            raise ValueError("unsupported strategy_id")
        if candidate.candidate_id in seen_ids:
            raise ValueError("duplicate candidate_id would double-count asset exposure")
        seen_ids.add(candidate.candidate_id)
        edge = _number(candidate.expected_net_edge_bps, "expected_net_edge_bps")
        uncertainty = _number(candidate.edge_uncertainty_bps, "edge_uncertainty_bps")
        requested = _number(candidate.requested_notional_usd, "requested_notional_usd")
        liquidity = _number(candidate.liquidity_cap_usd, "liquidity_cap_usd")
        if uncertainty < 0 or requested <= 0 or liquidity <= 0:
            raise ValueError("uncertainty must be nonnegative; requested size and liquidity cap must be positive")
        normalized.append((edge - uncertainty, candidate, requested, liquidity))

    if state.daily_loss_usd >= _number(policy.max_daily_loss_usd, "max_daily_loss_usd"):
        return PortfolioAllocation(tuple(
            AllocationDecision(c.candidate_id, c.strategy_id, edge, Decimal("0"), "DAILY_LOSS_LIMIT")
            for edge, c, _, _ in normalized
        ), Decimal("0"))
    if state.drawdown_pct >= _number(policy.max_drawdown_pct, "max_drawdown_pct"):
        return PortfolioAllocation(tuple(
            AllocationDecision(c.candidate_id, c.strategy_id, edge, Decimal("0"), "DRAWDOWN_LIMIT")
            for edge, c, _, _ in normalized
        ), Decimal("0"))

    normalized.sort(key=lambda row: (-row[0], row[1].candidate_id, row[1].strategy_id))
    total_cap = _number(policy.max_total_exposure_usd, "max_total_exposure_usd")
    position_cap = _number(policy.max_position_usd, "max_position_usd")
    strategy_cap = _number(policy.max_strategy_exposure_usd, "max_strategy_exposure_usd")
    group_cap = _number(policy.max_correlation_group_exposure_usd, "max_correlation_group_exposure_usd")
    min_edge = _number(policy.min_conservative_net_edge_bps, "min_conservative_net_edge_bps")
    current_total = _number(state.total_exposure_usd, "total_exposure_usd")
    strategy_used = {k: _number(v, f"strategy_exposure_usd[{k}]") for k, v in (state.strategy_exposure_usd or {}).items()}
    group_used = {k: _number(v, f"correlation_group_exposure_usd[{k}]") for k, v in (state.correlation_group_exposure_usd or {}).items()}
    open_positions = state.open_positions
    decisions = []
    proposed_total = Decimal("0")

    for edge, candidate, requested, liquidity in normalized:
        reason = "ALLOCATED"
        size = Decimal("0")
        if edge < min_edge:
            reason = "NET_EDGE_BELOW_FLOOR"
        elif open_positions >= policy.max_open_positions:
            reason = "OPEN_POSITION_LIMIT"
        else:
            remaining_total = total_cap - current_total - proposed_total
            remaining_strategy = strategy_cap - strategy_used.get(candidate.strategy_id, Decimal("0"))
            remaining_group = group_cap - group_used.get(candidate.correlation_group, Decimal("0"))
            size = min(requested, liquidity, position_cap, remaining_total, remaining_strategy, remaining_group)
            if size <= 0:
                size = Decimal("0")
                reason = "PORTFOLIO_RISK_CAP"
            else:
                proposed_total += size
                strategy_used[candidate.strategy_id] = strategy_used.get(candidate.strategy_id, Decimal("0")) + size
                group_used[candidate.correlation_group] = group_used.get(candidate.correlation_group, Decimal("0")) + size
                open_positions += 1
        decisions.append(AllocationDecision(
            candidate_id=candidate.candidate_id,
            strategy_id=candidate.strategy_id,
            conservative_net_edge_bps=edge,
            proposed_notional_usd=size,
            reason_code=reason,
        ))

    return PortfolioAllocation(tuple(decisions), proposed_total)
