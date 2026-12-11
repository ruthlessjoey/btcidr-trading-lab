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
    take_profit_pct: float = 0.18, volume_surge_threshold: float = 1.5,
    highs: Sequence[float] | None = None, lows: Sequence[float] | None = None,
) -> MemeSignalDecision:
    closes = list(closes)
    volumes_usd = list(volumes_usd)
    if len(closes) < 24 or len(volumes_usd) != len(closes):
        raise ValueError("At least 24 aligned candles are required")
    if any(volume is None for volume in volumes_usd):
        raise ValueError("Volume is required for every candle; missing volume is not zero volume")
    highs = list(closes) if highs is None else list(highs)
    lows = list(closes) if lows is None else list(lows)
    if len(highs) != len(closes) or len(lows) != len(closes):
        raise ValueError("High/low arrays must align with closes")
    values = list(closes) + list(volumes_usd) + highs + lows + [
        current_position_qty, avg_entry_price, available_cash_usd,
        allocation_fraction, stop_loss_pct, take_profit_pct, volume_surge_threshold,
    ]
    if not all(math.isfinite(float(x)) for x in values):
        raise ValueError("Strategy inputs must be finite")
    if any(float(x) <= 0 for x in closes + highs + lows) or any(float(x) < 0 for x in volumes_usd):
        raise ValueError("Invalid candle price or volume")
    if any(highs[i] < max(closes[i], lows[i]) or lows[i] > min(closes[i], highs[i]) for i in range(len(closes))):
        raise ValueError("Invalid high/low bounds")
    if min(current_position_qty, avg_entry_price, available_cash_usd) < 0:
        raise ValueError("Negative position or account value is not supported")
    if not 0 < allocation_fraction <= 0.25 or not 0 < stop_loss_pct < 0.5 or not 0 < take_profit_pct <= 5 or not 1.25 <= volume_surge_threshold <= 3.0:
        raise ValueError("Strategy parameters are outside supported bounds")

    last = float(closes[-1])
    fast = _ema(list(closes[-12:]), 5)
    slow = _ema(list(closes[-24:]), 13)
    prior_vol = list(volumes_usd[-11:-1])
    mean_vol = sum(prior_vol) / len(prior_vol) if prior_vol else 0.0
    vol_ratio = float(volumes_usd[-1]) / mean_vol if mean_vol > 0 else 0.0
    true_ranges = []
    for i in range(1, len(closes)):
        high = float(highs[i])
        low = float(lows[i])
        previous_close = float(closes[i-1])
        true_range = max(high - low, abs(high - previous_close), abs(low - previous_close))
        true_ranges.append(true_range / float(closes[i]))
    atr_fraction = sum(true_ranges[-14:]) / min(14, len(true_ranges)) if true_ranges else 0.0
    trend_confirmed = all(float(closes[i]) > float(closes[i-1]) for i in range(len(closes)-3, len(closes)))
    choppy_regime = atr_fraction < 0.0015
    indicators = {
        "ema_fast":fast, "ema_slow":slow, "volume_ratio":vol_ratio,
        "mark_price_usd":last, "atr_fraction":atr_fraction,
        "trend_confirmed":1.0 if trend_confirmed else 0.0,
        "choppy_regime":1.0 if choppy_regime else 0.0,
    }

    if current_position_qty > 0:
        if avg_entry_price <= 0:
            raise ValueError("An open position requires a positive average entry price")
        pnl = (last - avg_entry_price) / avg_entry_price
        indicators["pnl_fraction"] = pnl
        if pnl <= -stop_loss_pct:
            return MemeSignalDecision(SELL, current_position_qty, last, None, "Stop-loss threshold reached", "MOMENTUM_STOP_LOSS", indicators)
        if pnl >= take_profit_pct:
            return MemeSignalDecision(SELL, current_position_qty, last, None, "Take-profit threshold reached", "MOMENTUM_TAKE_PROFIT", indicators)
        high_water = max(float(x) for x in closes[-12:])
        trailing_distance = max(0.02, min(0.08, atr_fraction * 2.5))
        trailing_floor = high_water * (1.0 - trailing_distance)
        indicators.update({"high_water_price_usd":high_water, "trailing_floor_usd":trailing_floor})
        if pnl >= 0.06 and last <= trailing_floor:
            return MemeSignalDecision(SELL, current_position_qty, last, None, "Trailing profit lock triggered after trend extension", "MOMENTUM_TRAILING_LOCK", indicators)
        if fast < slow * 0.992:
            return MemeSignalDecision(SELL, current_position_qty, last, None, "EMA momentum reversed", "MOMENTUM_REVERSAL", indicators)
        return MemeSignalDecision(HOLD, 0.0, last, None, "Open position remains within exit thresholds", "MOMENTUM_HOLD", indicators)

    if not choppy_regime and fast > slow * 1.003 and trend_confirmed and vol_ratio >= volume_surge_threshold and available_cash_usd >= 10:
        quantity = available_cash_usd * allocation_fraction / last
        volatility_stop = max(0.02, min(stop_loss_pct, atr_fraction * 2.5))
        stop = last * (1.0 - volatility_stop)
        indicators.update({"requested_quantity":quantity, "stop_price_usd":stop})
        return MemeSignalDecision(BUY, quantity, last, stop, "Bullish EMA momentum with volume confirmation", "MOMENTUM_BUY", indicators)
    return MemeSignalDecision(HOLD, 0.0, last, None, "No qualifying momentum and volume setup", "MOMENTUM_HOLD", indicators)


class SolanaMemeMomentumS1(Strategy):
    strategy_id = "solana-meme-momentum"
    version = "solana-5m-v1"
    description = "5-minute EMA momentum with ATR regime filter, multi-candle confirmation, volume surge and volatility-aware exits."
    asset_classes = ("crypto",)
    market_types = ("spot",)
    quote_assets = ("SOL", "USDC")
    intervals_s = (300,)
    reason_codes = ("MOMENTUM_BUY", "MOMENTUM_STOP_LOSS", "MOMENTUM_TAKE_PROFIT", "MOMENTUM_REVERSAL", "MOMENTUM_TRAILING_LOCK", "MOMENTUM_HOLD")
    CONFIG_SCHEMA = {
        "current_position_qty": ParamSpec("float", 0.0, 0.0, None),
        "avg_entry_price": ParamSpec("float", 0.0, 0.0, None),
        "available_cash_usd": ParamSpec("float", 1000.0, 0.0, None),
        "allocation_fraction": ParamSpec("float", 0.05, 0.001, 0.25),
        "stop_loss_pct": ParamSpec("float", 0.08, 0.001, 0.499),
        "take_profit_pct": ParamSpec("float", 0.18, 0.001, 5.0),
        "volume_surge_threshold": ParamSpec("float", 1.5, 1.25, 3.0),
    }

    def required_history(self, config):
        return 24

    def evaluate(self, config, candles):
        if any(c.volume is None for c in candles):
            raise ValueError("Solana meme momentum requires volume on every candle")
        signal = evaluate_meme_momentum(
            closes=[c.close for c in candles],
            volumes_usd=[c.volume for c in candles],
            highs=[c.high for c in candles],
            lows=[c.low for c in candles],
            current_position_qty=config["current_position_qty"],
            avg_entry_price=config["avg_entry_price"],
            available_cash_usd=config["available_cash_usd"],
            allocation_fraction=config["allocation_fraction"],
            stop_loss_pct=config["stop_loss_pct"],
            take_profit_pct=config["take_profit_pct"],
            volume_surge_threshold=config["volume_surge_threshold"],
        )
        indicators = dict(signal.indicators)
        indicators["requested_quantity"] = signal.requested_quantity
        if signal.stop_price_usd is not None:
            indicators["stop_price_usd"] = signal.stop_price_usd
        return {"decision":signal.action, "reason_codes":[signal.reason_code],
                "reasons":[signal.reason], "indicators":indicators}
