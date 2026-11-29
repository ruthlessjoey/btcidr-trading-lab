"""Offline market-order availability mask for versioned historical research.

This module consumes a complete, independently verified SPOT status timeline.
It performs no I/O or source authentication itself. Callers must not pass
unverified, partial, or inferred intervals.
"""
from __future__ import annotations

import re
from typing import Any

INTERVAL_SECONDS = 3600
MAX_UNIX_TIMESTAMP = 253402300799
LEGACY_SEMANTICS_VERSION = "BITSTAMP_MARKETS_API_V2_PRE_2026_11_09_EXPLICIT"
CURRENT_SEMANTICS_VERSION = "BITSTAMP_MARKETS_API_V2_POST_2026_11_09"
LEGACY_SEMANTICS_END_EXCLUSIVE = 1794182400
CURRENT_SEMANTICS_START_INCLUSIVE = 1794268800
LEGACY_STATE_EVIDENCE_FIELDS = {
    "trading_source_ids",
    "matching_source_ids",
    "instant_and_market_orders_source_ids",
}
MAX_SOURCE_IDS_PER_INTERVAL = 32
MAX_SOURCE_ID_LENGTH = 128
_MARKET_PAIRS = {
    "btcusd": "BTC/USD",
    "ethusd": "ETH/USD",
    "xrpusd": "XRP/USD",
    "dogeusd": "DOGE/USD",
    "shibusd": "SHIB/USD",
    "pepeusd": "PEPE/USD",
    "solusd": "SOL/USD",
}
_SHA256 = re.compile(r"^[0-9a-f]{64}$")


class MarketOrderAvailabilityError(ValueError):
    """Status timeline is incomplete, malformed, or unsuitable for market orders."""


def _timestamp(value: object, field: str) -> int:
    if (isinstance(value, bool) or not isinstance(value, int)
            or value < 0 or value > MAX_UNIX_TIMESTAMP):
        raise MarketOrderAvailabilityError(
            f"{field} must be a supported Unix timestamp between 0 and year 9999"
        )
    return value


def build_market_order_availability_mask(
    candles: list[dict[str, Any]],
    status_intervals: list[dict[str, Any]],
    *,
    market_symbol: str,
    pair: str,
    status_timeline_sha256: str,
) -> dict[str, Any]:
    """Return market-order availability at every exact one-hour candle open.

    Status intervals must completely and contiguously cover the candle window.
    A fill is allowed only when SPOT order entry, matching, and instant/market
    orders are all Enabled at the exact candle open timestamp.
    """
    if (not isinstance(market_symbol, str)
            or market_symbol not in _MARKET_PAIRS
            or pair != _MARKET_PAIRS.get(market_symbol)):
        raise MarketOrderAvailabilityError(
            "mask market symbol and pair identity do not match the frozen SPOT universe"
        )
    if (not isinstance(status_timeline_sha256, str)
            or _SHA256.fullmatch(status_timeline_sha256) is None):
        raise MarketOrderAvailabilityError(
            "status timeline SHA-256 must be a lowercase 64-character digest"
        )
    if not isinstance(candles, list) or not candles:
        raise MarketOrderAvailabilityError("candles must be a non-empty list")
    if not isinstance(status_intervals, list) or not status_intervals:
        raise MarketOrderAvailabilityError(
            "a complete status interval timeline is required"
        )

    opens: list[int] = []
    previous_close: int | None = None
    for index, candle in enumerate(candles):
        if not isinstance(candle, dict):
            raise MarketOrderAvailabilityError(f"candle {index} must be an object")
        opened = _timestamp(
            candle.get("open_timestamp"), f"candle[{index}].open_timestamp"
        )
        closed = _timestamp(
            candle.get("timestamp"), f"candle[{index}].timestamp"
        )
        if opened % INTERVAL_SECONDS:
            raise MarketOrderAvailabilityError(
                f"candle {index} open is not aligned to the UTC hourly boundary"
            )
        if closed != opened + INTERVAL_SECONDS:
            raise MarketOrderAvailabilityError(
                f"candle {index} does not have an exact one-hour close boundary"
            )
        if previous_close is not None and opened != previous_close:
            raise MarketOrderAvailabilityError(
                "candle opens must form an exact contiguous UTC schedule"
            )
        opens.append(opened)
        previous_close = closed

    required = {
        "market_symbol", "pair", "start_timestamp", "end_timestamp",
        "market_type", "trading", "matching", "instant_and_market_orders",
        "source_ids", "status_semantics_version", "semantics_source_ids",
        "legacy_state_evidence",
    }
    cursor: int | None = None
    timeline_start: int | None = None
    normalized: list[dict[str, Any]] = []
    allowed_states = {"Enabled", "Disabled"}
    for index, interval in enumerate(status_intervals):
        if not isinstance(interval, dict) or set(interval) != required:
            raise MarketOrderAvailabilityError(
                f"status interval {index} schema is invalid"
            )
        start = _timestamp(
            interval["start_timestamp"], f"interval[{index}].start_timestamp"
        )
        end = _timestamp(
            interval["end_timestamp"], f"interval[{index}].end_timestamp"
        )
        if (interval["market_symbol"] != market_symbol
                or interval["pair"] != pair):
            raise MarketOrderAvailabilityError(
                f"status interval {index} belongs to a different market identity"
            )
        if end <= start:
            raise MarketOrderAvailabilityError(
                "status intervals have a gap, overlap, or invalid boundary"
            )
        if cursor is None:
            timeline_start = start
            if start > opens[0]:
                raise MarketOrderAvailabilityError(
                    "status timeline starts after the first candle open"
                )
        elif start != cursor:
            raise MarketOrderAvailabilityError(
                "status intervals have a gap, overlap, or invalid boundary"
            )
        if interval["market_type"] != "SPOT":
            raise MarketOrderAvailabilityError(
                "only SPOT status intervals are supported"
            )
        semantics_version = interval["status_semantics_version"]
        if not isinstance(semantics_version, str):
            raise MarketOrderAvailabilityError(
                f"interval {index} has no status semantics version"
            )
        semantics_source_ids = interval["semantics_source_ids"]
        if (
            not isinstance(semantics_source_ids, list)
            or not semantics_source_ids
            or len(semantics_source_ids) > MAX_SOURCE_IDS_PER_INTERVAL
            or any(not isinstance(source_id, str) or not source_id.strip()
                   or len(source_id) > MAX_SOURCE_ID_LENGTH
                   for source_id in semantics_source_ids)
            or len(set(semantics_source_ids)) != len(semantics_source_ids)
        ):
            raise MarketOrderAvailabilityError(
                f"interval {index} semantics source IDs are invalid"
            )
        legacy_evidence = interval["legacy_state_evidence"]
        if semantics_version == LEGACY_SEMANTICS_VERSION:
            if end > LEGACY_SEMANTICS_END_EXCLUSIVE:
                raise MarketOrderAvailabilityError(
                    "legacy status interval intersects the ambiguous 2026-11-09 semantics-change date"
                )
            if not isinstance(legacy_evidence, dict) or set(legacy_evidence) != LEGACY_STATE_EVIDENCE_FIELDS:
                raise MarketOrderAvailabilityError(
                    "legacy interval needs separate explicit evidence for each market state"
                )
            for field in LEGACY_STATE_EVIDENCE_FIELDS:
                evidence_ids = legacy_evidence[field]
                if (
                    not isinstance(evidence_ids, list)
                    or not evidence_ids
                    or len(evidence_ids) > MAX_SOURCE_IDS_PER_INTERVAL
                    or any(not isinstance(source_id, str) or not source_id.strip()
                           or len(source_id) > MAX_SOURCE_ID_LENGTH
                           for source_id in evidence_ids)
                    or len(set(evidence_ids)) != len(evidence_ids)
                ):
                    raise MarketOrderAvailabilityError(
                        f"legacy interval {field} is invalid"
                    )
        elif semantics_version == CURRENT_SEMANTICS_VERSION:
            if start < CURRENT_SEMANTICS_START_INCLUSIVE:
                raise MarketOrderAvailabilityError(
                    "current status semantics cannot be used before 2026-11-10T00:00:00Z"
                )
            if legacy_evidence is not None:
                raise MarketOrderAvailabilityError(
                    "current semantics interval must not include legacy state reconstruction evidence"
                )
        else:
            raise MarketOrderAvailabilityError(
                f"interval {index} has an unknown status semantics version"
            )
        states = {}
        for field in ("trading", "matching", "instant_and_market_orders"):
            state = interval[field]
            if not isinstance(state, str) or state not in allowed_states:
                raise MarketOrderAvailabilityError(
                    f"interval {index} has an unknown {field} state"
                )
            states[field] = state
        if (states["instant_and_market_orders"] == "Enabled"
                and (states["trading"] != "Enabled"
                     or states["matching"] != "Enabled")):
            raise MarketOrderAvailabilityError(
                f"interval {index} enables market orders while trading or matching is disabled"
            )
        source_ids = interval["source_ids"]
        if (
            not isinstance(source_ids, list)
            or not source_ids
            or len(source_ids) > MAX_SOURCE_IDS_PER_INTERVAL
            or any(
                not isinstance(source_id, str) or not source_id.strip()
                or len(source_id) > MAX_SOURCE_ID_LENGTH
                for source_id in source_ids
            )
            or len(set(source_ids)) != len(source_ids)
        ):
            raise MarketOrderAvailabilityError(
                f"interval {index} needs unique source evidence IDs"
            )
        normalized.append({
            "start_timestamp": start,
            "end_timestamp": end,
            "trading": interval["trading"],
            "matching": interval["matching"],
            "instant_and_market_orders": interval["instant_and_market_orders"],
            "status_semantics_version": semantics_version,
            "semantics_source_ids": list(semantics_source_ids),
            "legacy_state_evidence": legacy_evidence,
        })
        cursor = end

    if timeline_start is None or timeline_start > opens[0] or cursor is None or cursor < previous_close:
        raise MarketOrderAvailabilityError(
            "status timeline does not cover the entire first-open to last-close candle window"
        )

    availability: list[bool] = []
    interval_index = 0
    for opened in opens:
        while (
            interval_index < len(normalized)
            and opened >= normalized[interval_index]["end_timestamp"]
        ):
            interval_index += 1
        if interval_index >= len(normalized):
            raise MarketOrderAvailabilityError(
                "a candle open is outside verified status coverage"
            )
        interval = normalized[interval_index]
        if not interval["start_timestamp"] <= opened < interval["end_timestamp"]:
            raise MarketOrderAvailabilityError(
                "a candle open is not covered by exactly one status interval"
            )
        availability.append(
            interval["trading"] == "Enabled"
            and interval["matching"] == "Enabled"
            and interval["instant_and_market_orders"] == "Enabled"
        )

    blocked = [
        opened for opened, allowed in zip(opens, availability)
        if not allowed
    ]
    evidence_source_ids_set: set[str] = set()
    for interval in status_intervals:
        evidence_source_ids_set.update(interval["source_ids"])
        evidence_source_ids_set.update(interval["semantics_source_ids"])
        legacy_evidence = interval["legacy_state_evidence"]
        if legacy_evidence is not None:
            for field in LEGACY_STATE_EVIDENCE_FIELDS:
                evidence_source_ids_set.update(legacy_evidence[field])
    evidence_source_ids = sorted(evidence_source_ids_set)
    return {
        "status": "MARKET_ORDER_AVAILABILITY_MASK_BUILT_V1",
        "source_evidence_authentication": "NOT_PERFORMED_BY_MASK_MODULE",
        "market_symbol": market_symbol,
        "pair": pair,
        "status_timeline_sha256": status_timeline_sha256,
        "status_evidence_source_ids": evidence_source_ids,
        "candle_count": len(candles),
        "status_interval_count": len(normalized),
        "status_semantics_versions": sorted({
            interval["status_semantics_version"] for interval in normalized
        }),
        "coverage_start_timestamp": opens[0],
        "coverage_end_timestamp": previous_close,
        "execution_allowed_at_open": availability,
        "blocked_open_timestamps": blocked,
    }
