"""Deterministic, offline feature calculations for validated OHLCV candles.

This module defines calculation semantics only. It does not choose thresholds,
generate orders, fetch market data, infer missing candles, or authorize PAPER/LIVE.
Inputs must already be normalized and validated by markets.candles.Candle.
The feature catalog is immutable so feature identity and units cannot drift at runtime.
Every result hashes the canonical basis candle so separate features can be snapshot-aligned.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, localcontext
from hashlib import sha256
from types import MappingProxyType
from typing import Mapping, Sequence

from ..candles import Candle


@dataclass(frozen=True)
class FeatureDefinition:
    feature_id: str
    unit: str
    required_candles: int
    description: str


@dataclass(frozen=True)
class FeatureValue:
    feature_id: str
    value: Decimal
    unit: str
    observations: int
    basis_open_time_s: int
    basis_candle_sha256: str

    def to_dict(self) -> dict[str, object]:
        return {
            "feature_id": self.feature_id,
            "value": str(self.value),
            "unit": self.unit,
            "observations": self.observations,
            "basis_open_time_s": self.basis_open_time_s,
            "basis_candle_sha256": self.basis_candle_sha256,
        }


FEATURE_CATALOG: Mapping[str, FeatureDefinition] = MappingProxyType({
    "close_return_bps_1": FeatureDefinition(
        "close_return_bps_1", "bps", 2,
        "Simple close-to-close return for the latest candle.",
    ),
    "sma_gap_bps_20": FeatureDefinition(
        "sma_gap_bps_20", "bps", 20,
        "Latest close relative to the arithmetic mean of the latest 20 closes.",
    ),
    "volume_ratio_bps_20": FeatureDefinition(
        "volume_ratio_bps_20", "ratio_bps", 21,
        "Latest volume divided by the mean volume of the preceding 20 candles, times 10000.",
    ),
    "atr_bps_14": FeatureDefinition(
        "atr_bps_14", "bps", 15,
        "Mean true range over the latest 14 intervals divided by the latest close, times 10000.",
    ),
    "realized_volatility_bps_20": FeatureDefinition(
        "realized_volatility_bps_20", "bps", 21,
        "Population standard deviation of the latest 20 natural-log close returns, times 10000.",
    ),
    "candle_body_bps_1": FeatureDefinition(
        "candle_body_bps_1", "bps", 1,
        "Latest candle close-minus-open divided by open, times 10000.",
    ),
    "close_location_bps_1": FeatureDefinition(
        "close_location_bps_1", "bps", 1,
        "Latest close location within the high-low range, scaled to 0 through 10000.",
    ),
})


class FeatureCalculationError(ValueError):
    """Feature inputs are insufficient, ambiguous, or invalid."""


def _decimal(value: object, field: str) -> Decimal:
    if isinstance(value, bool):
        raise FeatureCalculationError(f"{field} must not be boolean")
    try:
        result = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise FeatureCalculationError(f"{field} must be a finite decimal") from exc
    if not result.is_finite():
        raise FeatureCalculationError(f"{field} must be a finite decimal")
    return result


def _validated_window(candles: Sequence[Candle], feature_id: str) -> tuple[Candle, ...]:
    if isinstance(candles, (str, bytes)) or not isinstance(candles, (tuple, list)):
        raise TypeError("candles must be a tuple or list of Candle values")
    if not isinstance(feature_id, str):
        raise TypeError("feature_id must be text")
    definition = FEATURE_CATALOG.get(feature_id)
    if definition is None:
        raise FeatureCalculationError(f"unsupported feature_id: {feature_id}")
    if len(candles) < definition.required_candles:
        raise FeatureCalculationError(
            f"{feature_id} requires {definition.required_candles} candles"
        )
    if any(not isinstance(candle, Candle) for candle in candles):
        raise TypeError("every input must be a validated Candle")
    window = tuple(candles[-definition.required_candles:])
    if len(window) > 1:
        intervals = [
            window[index].open_time_s - window[index - 1].open_time_s
            for index in range(1, len(window))
        ]
        if any(delta <= 0 for delta in intervals):
            raise FeatureCalculationError("candle timestamps must be strictly increasing")
        if len(set(intervals)) != 1:
            raise FeatureCalculationError("candle timestamps must have a constant interval")
    return window


def _result(feature_id: str, value: Decimal, observations: int, basis_candle: Candle) -> FeatureValue:
    if not value.is_finite():
        raise FeatureCalculationError("calculated feature must be finite")
    definition = FEATURE_CATALOG[feature_id]
    basis_digest = sha256(basis_candle.to_json().encode("utf-8")).hexdigest()
    return FeatureValue(
        feature_id, value, definition.unit, observations,
        basis_candle.open_time_s, basis_digest,
    )


def _calculate_feature(candles: Sequence[Candle], feature_id: str) -> FeatureValue:
    """Calculate one catalogued feature using only the supplied trailing candles."""
    window = _validated_window(candles, feature_id)
    latest = window[-1]

    if feature_id == "close_return_bps_1":
        previous_close = _decimal(window[-2].close, "previous close")
        value = (_decimal(latest.close, "latest close") / previous_close - 1) * 10000
        return _result(feature_id, value, 2, latest)

    if feature_id == "sma_gap_bps_20":
        closes = [_decimal(item.close, "close") for item in window]
        mean_close = sum(closes, Decimal("0")) / Decimal(len(closes))
        value = (closes[-1] / mean_close - 1) * 10000
        return _result(feature_id, value, len(window), latest)

    if feature_id == "volume_ratio_bps_20":
        volumes = [item.volume for item in window]
        if any(volume is None for volume in volumes):
            raise FeatureCalculationError("volume_ratio_bps_20 requires supplied volume on every candle")
        latest_volume = _decimal(volumes[-1], "latest volume")
        baseline = sum(
            (_decimal(volume, "baseline volume") for volume in volumes[:-1]),
            Decimal("0"),
        ) / Decimal(20)
        if baseline <= 0:
            raise FeatureCalculationError("volume baseline must be positive")
        return _result(feature_id, latest_volume / baseline * 10000, len(window), latest)

    if feature_id == "atr_bps_14":
        true_ranges = []
        for index in range(1, len(window)):
            current = window[index]
            previous_close = _decimal(window[index - 1].close, "previous close")
            high = _decimal(current.high, "high")
            low = _decimal(current.low, "low")
            true_ranges.append(max(
                high - low,
                abs(high - previous_close),
                abs(low - previous_close),
            ))
        atr = sum(true_ranges, Decimal("0")) / Decimal(14)
        value = atr / _decimal(latest.close, "latest close") * 10000
        return _result(feature_id, value, len(window), latest)

    if feature_id == "realized_volatility_bps_20":
        closes = [_decimal(item.close, "close") for item in window]
        with localcontext() as context:
            context.prec = 40
            returns = [(closes[index] / closes[index - 1]).ln()
                       for index in range(1, len(closes))]
            mean_return = sum(returns, Decimal("0")) / Decimal(20)
            variance = sum(
                ((value - mean_return) ** 2 for value in returns),
                Decimal("0"),
            ) / Decimal(20)
            value = variance.sqrt() * Decimal(10000)
        return _result(feature_id, value, len(window), latest)

    if feature_id == "candle_body_bps_1":
        value = (
            (_decimal(latest.close, "close") - _decimal(latest.open, "open"))
            / _decimal(latest.open, "open") * 10000
        )
        return _result(feature_id, value, 1, latest)

    if feature_id == "close_location_bps_1":
        high = _decimal(latest.high, "high")
        low = _decimal(latest.low, "low")
        if high == low:
            raise FeatureCalculationError("close location is undefined for a zero-range candle")
        value = (
            (_decimal(latest.close, "close") - low) / (high - low) * 10000
        )
        return _result(feature_id, value, 1, latest)

    raise FeatureCalculationError(f"feature has no calculation implementation: {feature_id}")


def calculate_feature(candles: Sequence[Candle], feature_id: str) -> FeatureValue:
    """Calculate with a fixed Decimal precision independent of caller context."""
    with localcontext() as context:
        context.prec = 40
        return _calculate_feature(candles, feature_id)


def calculate_features(
    candles: Sequence[Candle],
    feature_ids: Sequence[str],
) -> tuple[FeatureValue, ...]:
    """Calculate a unique, explicitly requested set of features in caller order."""
    if isinstance(feature_ids, (str, bytes)) or not isinstance(feature_ids, (tuple, list)):
        raise TypeError("feature_ids must be a tuple or list")
    if not feature_ids:
        raise FeatureCalculationError("at least one feature_id is required")
    if any(not isinstance(item, str) for item in feature_ids):
        raise TypeError("every feature_id must be text")
    if len(set(feature_ids)) != len(feature_ids):
        raise FeatureCalculationError("feature_ids must not contain duplicates")
    return tuple(calculate_feature(candles, item) for item in feature_ids)
