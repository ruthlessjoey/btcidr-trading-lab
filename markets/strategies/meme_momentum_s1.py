"""Five-minute Solana meme momentum strategy implementing the real M5 Strategy contract."""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Sequence

from markets.strategies.contract import BUY, HOLD, SELL, ParamSpec, Strategy


@dataclass(frozen=True)
class MemeSignalDecision:
    action: str
    requested_quantity: float
    mark_price_usd: float
    stop_price_usd: float | None
    reason: str
    reason_code: str
    indicators: dict[str, float]


def _ema(values: Sequence[float], period: int) -> float:
    if not values or period < 1:
        raise ValueError("EMA requires values and a positive period")
    k = 2.0 / (period + 1)
    result = float(values[0])
    for value in values[1:]:
        result = float(value) * k + result * (1.0 - k)
    return result


def evaluate_meme_momentum(
    *, closes: Sequence[float], volumes_usd: Sequence[float],
    current_position_qty: float, avg_entry_price: float, available_cash_usd: float,
    allocation_fraction: float = 0.05, stop_loss_pct: float = 0.08,
    take_profit_pct: float = 0.18,
) -> MemeSignalDecision:
    if len(closes) < 24 or len(volumes_usd) != len(closes):
        raise ValueError("At least 24 aligned candles are required")
    values = list(closes) + list(volumes_usd) + [
        current_position_qty, avg_entry_price, available_cash_usd,
        allocation_fraction, stop_loss_pct, take_profit_pct,
    ]
    if not all(math.isfinite(float(x)) for x in values):
        raise ValueError("Strategy inputs must be finite")
    if any(float(x) <= 0 for x in closes) or any(float(x) < 0 for x in volumes_usd):
        raise ValueError("Invalid candle price or volume")
    if min(current_position_qty, avg_entry_price, available_cash_usd) < 0:
        raise ValueError("Negative position or account value is not supported")
    if not 0 < allocation_fraction <= 0.25 or not 0 < stop_loss_pct < 0.5 or not 0 < take_profit_pct <= 5:
        raise ValueError("Strategy parameters are outside supported bounds")

    last = float(closes[-1])
    fast = _ema(list(closes[-12:]), 5)
    slow = _ema(list(closes[-24:]), 13)
    prior_vol = list(volumes_usd[-11:-1])
    mean_vol = sum(prior_vol) / len(prior_vol) if prior_vol else 0.0
    vol_ratio = float(volumes_usd[-1]) / mean_vol if mean_vol > 0 else 0.0
    indicators = {"ema_fast":fast, "ema_slow":slow, "volume_ratio":vol_ratio, "mark_price_usd":last}

    if current_position_qty > 0:
        if avg_entry_price <= 0:
            raise ValueError("An open position requires a positive average entry price")
        pnl = (last - avg_entry_price) / avg_entry_price
        indicators["pnl_fraction"] = pnl
        if pnl <= -stop_loss_pct:
            return MemeSignalDecision(SELL, current_position_qty, last, None, "Stop-loss threshold reached", "MOMENTUM_STOP_LOSS", indicators)
        if pnl >= take_profit_pct:
            return MemeSignalDecision(SELL, current_position_qty, last, None, "Take-profit threshold reached", "MOMENTUM_TAKE_PROFIT", indicators)
        if fast < slow * 0.992:
            return MemeSignalDecision(SELL, current_position_qty, last, None, "EMA momentum reversed", "MOMENTUM_REVERSAL", indicators)
        return MemeSignalDecision(HOLD, 0.0, last, None, "Open position remains within exit thresholds", "MOMENTUM_HOLD", indicators)

    if fast > slow * 1.003 and vol_ratio >= 1.25 and available_cash_usd >= 10:
        quantity = available_cash_usd * allocation_fraction / last
        stop = last * (1.0 - stop_loss_pct)
        indicators.update({"requested_quantity":quantity, "stop_price_usd":stop})
        return MemeSignalDecision(BUY, quantity, last, stop, "Bullish EMA momentum with volume confirmation", "MOMENTUM_BUY", indicators)
    return MemeSignalDecision(HOLD, 0.0, last, None, "No qualifying momentum and volume setup", "MOMENTUM_HOLD", indicators)


class SolanaMemeMomentumS1(Strategy):
    strategy_id = "solana-meme-momentum"
    version = "solana-5m-v1"
    description = "5-minute EMA momentum, volume confirmation, stop-loss and take-profit research strategy."
    asset_classes = ("crypto",)
    market_types = ("spot",)
    quote_assets = ("SOL",)
    intervals_s = (300,)
    reason_codes = ("MOMENTUM_BUY", "MOMENTUM_STOP_LOSS", "MOMENTUM_TAKE_PROFIT", "MOMENTUM_REVERSAL", "MOMENTUM_HOLD")
    CONFIG_SCHEMA = {
        "current_position_qty": ParamSpec("float", 0.0, 0.0, None),
        "avg_entry_price": ParamSpec("float", 0.0, 0.0, None),
        "available_cash_usd": ParamSpec("float", 1000.0, 0.0, None),
        "allocation_fraction": ParamSpec("float", 0.05, 0.001, 0.25),
        "stop_loss_pct": ParamSpec("float", 0.08, 0.001, 0.499),
        "take_profit_pct": ParamSpec("float", 0.18, 0.001, 5.0),
    }

    def required_history(self, config):
        return 24

    def evaluate(self, config, candles):
        signal = evaluate_meme_momentum(
            closes=[c.close for c in candles],
            volumes_usd=[0.0 if c.volume is None else c.volume for c in candles],
            current_position_qty=config["current_position_qty"],
            avg_entry_price=config["avg_entry_price"],
            available_cash_usd=config["available_cash_usd"],
            allocation_fraction=config["allocation_fraction"],
            stop_loss_pct=config["stop_loss_pct"],
            take_profit_pct=config["take_profit_pct"],
        )
        indicators = dict(signal.indicators)
        indicators["requested_quantity"] = signal.requested_quantity
        if signal.stop_price_usd is not None:
            indicators["stop_price_usd"] = signal.stop_price_usd
        return {"decision":signal.action, "reason_codes":[signal.reason_code],
                "reasons":[signal.reason], "indicators":indicators}
