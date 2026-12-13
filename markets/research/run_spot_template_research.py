"""Bounded exploratory replay of frozen templates on current Binance Spot markets.

This is a gross-only, survivorship-biased research screen. It is not a
walk-forward acceptance run, a profitability claim, or PAPER authorization.
Raw daily candles remain in memory and only aggregate statistics are printed.
"""
from __future__ import annotations

import argparse
from decimal import Decimal, localcontext
import json
from typing import Callable

from .binance_spot_history import (
    DEFAULT_DAILY_CANDLE_LIMIT,
    INTERVAL_SECONDS,
    fetch_binance_spot_history,
)
from .binance_spot_universe import scan_binance_spot_universe
from .ohlcv_simulator import (
    SimulationCostAssumptions,
    SimulationPolicy,
    simulate_compiled_plan,
)
from .strategy_templates import compile_all_strategy_templates


MAX_EXPLORATORY_MARKETS = 50
ZERO_COST_ASSUMPTIONS = SimulationCostAssumptions(
    fee_cost_bps=Decimal("0"),
    spread_cost_bps=Decimal("0"),
    slippage_cost_bps=Decimal("0"),
    market_impact_cost_bps=Decimal("0"),
    assumption_id="gross_only_no_costs_not_net_profitability",
)
DEFAULT_SIMULATION_POLICY = SimulationPolicy(
    stop_loss_bps=Decimal("100"),
    take_profit_bps=Decimal("200"),
    max_holding_bars=10,
    cooldown_bars=1,
)


def _drawdown_pct(trades) -> Decimal:
    with localcontext() as context:
        context.prec = 40
        equity = Decimal("1")
        peak = Decimal("1")
        worst = Decimal("0")
        for item in trades:
            equity *= Decimal("1") + item.gross_return_bps / Decimal("10000")
            if equity > peak:
                peak = equity
            if peak > 0:
                drawdown = (peak - equity) / peak * Decimal("100")
                worst = max(worst, drawdown)
        return worst


def _strategy_summary(per_market_trades: list[tuple[str, tuple]]) -> dict[str, object]:
    trades = [trade for _, rows in per_market_trades for trade in rows]
    returns = [item.gross_return_bps for item in trades]
    count = len(returns)
    wins = sum(value > 0 for value in returns)
    losses = sum(value < 0 for value in returns)
    gross_profit = sum((value for value in returns if value > 0), Decimal("0"))
    gross_loss = abs(sum((value for value in returns if value < 0), Decimal("0")))
    expectancy = sum(returns, Decimal("0")) / count if count else Decimal("0")
    profit_factor = gross_profit / gross_loss if gross_loss else None
    worst_market_drawdown = max(
        (_drawdown_pct(rows) for _, rows in per_market_trades if rows),
        default=Decimal("0"),
    )
    return {
        "markets_with_history": len(per_market_trades),
        "closed_trades": count,
        "wins": wins,
        "losses": losses,
        "gross_win_rate_pct": str((Decimal(wins) / count * Decimal("100")) if count else Decimal("0")),
        "gross_expectancy_bps_per_trade": str(expectancy),
        "gross_profit_factor": str(profit_factor) if profit_factor is not None else None,
        "worst_single_market_gross_drawdown_pct": str(worst_market_drawdown),
        "break_even_all_in_round_trip_cost_bps": str(expectancy),
    }


def run_exploratory_research(
    *,
    max_markets: int = MAX_EXPLORATORY_MARKETS,
    interval: str = "1d",
    candle_limit: int = DEFAULT_DAILY_CANDLE_LIMIT,
    scan_fn: Callable = scan_binance_spot_universe,
    history_fn: Callable = fetch_binance_spot_daily_history,
    simulate_fn: Callable = simulate_compiled_plan,
) -> dict[str, object]:
    """Run six frozen templates over a bounded current-active spot shortlist."""
    if isinstance(max_markets, bool) or not isinstance(max_markets, int) or not 1 <= max_markets <= MAX_EXPLORATORY_MARKETS:
        raise ValueError(f"max_markets must be between 1 and {MAX_EXPLORATORY_MARKETS}")
    if not isinstance(interval, str) or interval not in INTERVAL_SECONDS:
        raise ValueError("interval must be one of 5m, 15m, 1h, 4h, or 1d")
    if isinstance(candle_limit, bool) or not isinstance(candle_limit, int) or not 21 <= candle_limit <= 1000:
        raise ValueError("candle_limit must be between 21 and 1000")

    scan = scan_fn(max_listing_probes=200)
    eligible_symbols = [
        item.symbol for item in scan.results
        if item.market_eligible_for_research_screen
    ]
    selected_symbols = tuple(eligible_symbols[:max_markets])
    history = history_fn(selected_symbols, interval=interval, limit=candle_limit) if selected_symbols else None
    accepted = tuple(item for item in history.histories if item.accepted) if history else ()
    templates = compile_all_strategy_templates()
    by_strategy: dict[str, list[tuple[str, tuple]]] = {
        item.strategy_id: [] for item in templates
    }

    for market_history in accepted:
        for template in templates:
            result = simulate_fn(
                template.compiled_plan,
                market_history.candles,
                DEFAULT_SIMULATION_POLICY,
                ZERO_COST_ASSUMPTIONS,
            )
            by_strategy[template.strategy_id].append(
                (market_history.symbol, result.trades)
            )

    return {
        "status": "EXPLORATORY_GROSS_ONLY",
        "data_scope": "CURRENT_ACTIVE_BINANCE_SPOT_UNIVERSE_SURVIVORSHIP_BIASED",
        "timeframe": interval,
        "candle_limit": candle_limit,
        "screened_eligible_markets": scan.eligible_count,
        "history_symbols_requested": len(selected_symbols),
        "history_symbols_accepted": len(accepted),
        "history_symbols_rejected": len(selected_symbols) - len(accepted),
        "closed_daily_candles_loaded": history.total_closed_candles if history else 0,
        "in_memory_dataset_sha256": history.dataset_sha256 if history else None,
        "strategy_templates": len(templates),
        "market_strategy_arms_run": len(accepted) * len(templates),
        "simulation_policy": {
            "stop_loss_bps": str(DEFAULT_SIMULATION_POLICY.stop_loss_bps),
            "take_profit_bps": str(DEFAULT_SIMULATION_POLICY.take_profit_bps),
            "max_holding_bars": DEFAULT_SIMULATION_POLICY.max_holding_bars,
            "cooldown_bars": DEFAULT_SIMULATION_POLICY.cooldown_bars,
        },
        "cost_treatment": "ZERO_COST_GROSS_ONLY; break-even cost is reported, actual fees/spread/slippage/impact are not estimated",
        "strategies": {
            strategy_id: _strategy_summary(rows)
            for strategy_id, rows in sorted(by_strategy.items())
        },
        "walk_forward_status": "NOT_RUN",
        "point_in_time_universe_status": "NOT_ESTABLISHED_CURRENT_SURVIVORS_ONLY",
        "net_profitability_established": False,
        "seventy_percent_oos_win_rate_established": False,
        "paper_eligible": False,
        "execution_authorized": False,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run bounded gross-only Binance Spot strategy-template research.")
    parser.add_argument("--max-markets", type=int, default=MAX_EXPLORATORY_MARKETS)
    parser.add_argument("--interval", choices=tuple(INTERVAL_SECONDS), default="1d")
    parser.add_argument("--candle-limit", type=int, default=DEFAULT_DAILY_CANDLE_LIMIT)
    args = parser.parse_args(argv)
    result = run_exploratory_research(
        max_markets=args.max_markets, interval=args.interval, candle_limit=args.candle_limit
    )
    print(json.dumps(result, sort_keys=True, separators=(",", ":"), allow_nan=False))
    return 0 if result["history_symbols_accepted"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
