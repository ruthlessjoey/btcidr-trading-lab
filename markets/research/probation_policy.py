"""Strict research probation policy for long-only spot strategy/market arms.

This module creates research identifiers and a reusable walk-forward gate only.
It does not run bots, fetch market data, allocate capital, or authorize PAPER/LIVE.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
import re

from .portfolio_allocator import SUPPORTED_STRATEGIES
from .walk_forward import WalkForwardPolicy


@dataclass(frozen=True)
class ProbationArm:
    arm_id: str
    strategy_id: str
    market_symbol: str


def build_probation_arms(verified_spot_symbols: tuple[str, ...]) -> tuple[ProbationArm, ...]:
    """Build one research arm per supported strategy × verified spot market.

    The caller must supply an independently verified spot-only allowlist. Symbols
    are identifiers, not proof of venue instrument type or data rights.
    """
    if not isinstance(verified_spot_symbols, tuple) or not verified_spot_symbols:
        raise ValueError("verified_spot_symbols must be a non-empty tuple")
    if len(set(verified_spot_symbols)) != len(verified_spot_symbols):
        raise ValueError("duplicate market symbols are not permitted")
    for symbol in verified_spot_symbols:
        if not isinstance(symbol, str) or re.fullmatch(r"[A-Z0-9]{5,20}", symbol) is None:
            raise ValueError("market symbols must be canonical uppercase spot identifiers")
    return tuple(
        ProbationArm(
            arm_id=f"{strategy_id}@{symbol}",
            strategy_id=strategy_id,
            market_symbol=symbol,
        )
        for symbol in sorted(verified_spot_symbols)
        for strategy_id in sorted(SUPPORTED_STRATEGIES)
    )


def strict_probation_policy() -> WalkForwardPolicy:
    """Return the V1 acceptance gate, including the requested 70% OOS win rate.

    Thresholds apply independently to every fold; all required regimes and the
    family-wise corrected exact sign test must also pass.
    """
    return WalkForwardPolicy(
        min_oos_folds=4,
        min_trades_per_fold=60,
        min_total_oos_trades=240,
        familywise_alpha=Decimal("0.01"),
        required_regimes=("high_volatility", "low_volatility", "range", "trend"),
        min_win_rate=Decimal("0.70"),
        min_net_expectancy_bps=Decimal("5"),
        max_drawdown_pct=Decimal("10"),
        max_worst_trade_loss_bps=Decimal("200"),
        min_profit_factor=Decimal("1.50"),
    )
