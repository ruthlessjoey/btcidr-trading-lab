"""Deterministic, offline spot-market universe screening.

Screens caller-supplied metadata only: no network, persistence, historical
admission, signal generation, PAPER execution, wallet access, or order placement.
A screen pass does not prove source authenticity, rights, depth, or profitability.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Iterable


@dataclass(frozen=True)
class SpotMarketSnapshot:
    venue_id: str
    symbol: str
    base_asset: str
    quote_asset: str
    instrument_type: str
    trading_status: str
    spot_trading_allowed: bool
    quote_volume_24h: Decimal
    trade_count_24h: int
    bid_price: Decimal
    ask_price: Decimal
    first_available_candle_at_utc: datetime
    captured_at_utc: datetime


@dataclass(frozen=True)
class UniversePolicy:
    allowed_venues: tuple[str, ...]
    allowed_quote_assets: tuple[str, ...]
    excluded_base_assets: tuple[str, ...]
    excluded_base_suffixes: tuple[str, ...]
    min_quote_volume_24h: Decimal
    min_trade_count_24h: int
    max_spread_bps: Decimal
    min_history_age_seconds: int
    max_snapshot_age_seconds: int
    max_future_skew_seconds: int = 5


@dataclass(frozen=True)
class MarketScreenResult:
    venue_id: str
    symbol: str
    status: str
    reason_codes: tuple[str, ...]
    spread_bps: Decimal | None
    market_eligible_for_research_screen: bool
    research_admitted: bool = False
    paper_eligible: bool = False
    execution_authorized: bool = False


def _decimal(value: object) -> Decimal | None:
    if isinstance(value, bool):
        return None
    try:
        result = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None
    return result if result.is_finite() else None


def _utc(value: object) -> datetime | None:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        return None
    return value.astimezone(timezone.utc)


def _valid_identifier(value: object) -> bool:
    if not isinstance(value, str) or not value or value != value.strip():
        return False
    if value != value.lower() and value != value.upper():
        return False
    return all(character in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_." for character in value.upper())


def _valid_asset_identifier(value: object) -> bool:
    return _valid_identifier(value) and value == value.upper()


def _validate_policy(policy: UniversePolicy) -> tuple[Decimal, Decimal]:
    if not isinstance(policy, UniversePolicy):
        raise TypeError("policy must be UniversePolicy")
    for field in ("allowed_venues", "allowed_quote_assets", "excluded_base_assets", "excluded_base_suffixes"):
        values = getattr(policy, field)
        if not isinstance(values, tuple) or any(not _valid_identifier(value) for value in values):
            raise ValueError(f"{field} must be a tuple of normalized identifiers")
        if len(set(values)) != len(values):
            raise ValueError(f"{field} must not contain duplicates")
    if not policy.allowed_venues or not policy.allowed_quote_assets:
        raise ValueError("venue and quote allowlists must not be empty")
    min_volume = _decimal(policy.min_quote_volume_24h)
    max_spread = _decimal(policy.max_spread_bps)
    if min_volume is None or min_volume < 0:
        raise ValueError("min_quote_volume_24h must be a finite nonnegative decimal")
    if max_spread is None or max_spread < 0:
        raise ValueError("max_spread_bps must be a finite nonnegative decimal")
    for field in ("min_trade_count_24h", "min_history_age_seconds", "max_snapshot_age_seconds",
                  "max_future_skew_seconds"):
        value = getattr(policy, field)
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(f"{field} must be a nonnegative integer")
    return min_volume, max_spread


def screen_market(
    snapshot: SpotMarketSnapshot,
    policy: UniversePolicy,
    *,
    now_utc: datetime,
) -> MarketScreenResult:
    """Screen one snapshot. Missing, malformed, stale, or unsupported data fails closed."""
    min_volume, max_spread = _validate_policy(policy)
    if not isinstance(snapshot, SpotMarketSnapshot):
        raise TypeError("snapshot must be SpotMarketSnapshot")
    now = _utc(now_utc)
    if now is None:
        raise ValueError("now_utc must be timezone-aware")

    reasons: list[str] = []
    if not _valid_identifier(snapshot.venue_id) or snapshot.venue_id not in policy.allowed_venues:
        reasons.append("VENUE_NOT_ALLOWLISTED")
    if not _valid_asset_identifier(snapshot.symbol):
        reasons.append("INVALID_SYMBOL")
    if not _valid_asset_identifier(snapshot.base_asset) or not _valid_asset_identifier(snapshot.quote_asset):
        reasons.append("INVALID_ASSET_IDENTITY")
    if snapshot.quote_asset not in policy.allowed_quote_assets:
        reasons.append("QUOTE_ASSET_NOT_ALLOWLISTED")
    if snapshot.instrument_type != "spot" or snapshot.spot_trading_allowed is not True:
        reasons.append("NOT_EXPLICITLY_SPOT_ENABLED")
    if snapshot.trading_status != "TRADING":
        reasons.append("MARKET_NOT_TRADING")
    if snapshot.base_asset in policy.excluded_base_assets:
        reasons.append("BASE_ASSET_EXCLUDED")
    if isinstance(snapshot.base_asset, str) and any(
        snapshot.base_asset.endswith(suffix) for suffix in policy.excluded_base_suffixes
    ):
        reasons.append("LEVERAGED_OR_INVERSE_TOKEN_PATTERN")

    volume = _decimal(snapshot.quote_volume_24h)
    if volume is None or volume < min_volume:
        reasons.append("INSUFFICIENT_OR_INVALID_QUOTE_VOLUME")
    trades = snapshot.trade_count_24h
    if isinstance(trades, bool) or not isinstance(trades, int) or trades < policy.min_trade_count_24h:
        reasons.append("INSUFFICIENT_OR_INVALID_TRADE_COUNT")

    bid = _decimal(snapshot.bid_price)
    ask = _decimal(snapshot.ask_price)
    spread: Decimal | None = None
    if bid is None or ask is None or bid <= 0 or ask <= 0 or ask < bid:
        reasons.append("INVALID_BID_ASK")
    else:
        midpoint = (bid + ask) / Decimal("2")
        spread = ((ask - bid) / midpoint) * Decimal("10000")
        if spread > max_spread:
            reasons.append("SPREAD_ABOVE_LIMIT")

    listed = _utc(snapshot.first_available_candle_at_utc)
    captured = _utc(snapshot.captured_at_utc)
    if listed is None:
        reasons.append("HISTORY_START_MISSING_OR_NAIVE")
    elif listed > now:
        reasons.append("HISTORY_START_IN_FUTURE")
    elif (now - listed).total_seconds() < policy.min_history_age_seconds:
        reasons.append("INSUFFICIENT_HISTORY_AGE")

    if captured is None:
        reasons.append("CAPTURE_TIME_MISSING_OR_NAIVE")
    else:
        age = (now - captured).total_seconds()
        if age < -policy.max_future_skew_seconds:
            reasons.append("CAPTURE_TIME_IN_FUTURE")
        elif age > policy.max_snapshot_age_seconds:
            reasons.append("SNAPSHOT_STALE")

    reason_codes = tuple(dict.fromkeys(reasons))
    passed = not reason_codes
    return MarketScreenResult(
        venue_id=snapshot.venue_id if isinstance(snapshot.venue_id, str) else "",
        symbol=snapshot.symbol if isinstance(snapshot.symbol, str) else "",
        status="SCREEN_PASS" if passed else "REJECTED",
        reason_codes=reason_codes,
        spread_bps=spread,
        market_eligible_for_research_screen=passed,
    )


def screen_universe(
    snapshots: Iterable[SpotMarketSnapshot],
    policy: UniversePolicy,
    *,
    now_utc: datetime,
) -> tuple[MarketScreenResult, ...]:
    """Screen a batch deterministically; duplicate venue/symbol identities all fail closed."""
    _validate_policy(policy)
    items = tuple(snapshots)
    if any(not isinstance(item, SpotMarketSnapshot) for item in items):
        raise TypeError("every snapshot must be SpotMarketSnapshot")
    keys: list[tuple[str, str] | None] = []
    counts: dict[tuple[str, str], int] = {}
    for item in items:
        key = (item.venue_id, item.symbol) if isinstance(item.venue_id, str) and isinstance(item.symbol, str) else None
        keys.append(key)
        if key is not None:
            counts[key] = counts.get(key, 0) + 1

    results = []
    for item, key in zip(items, keys):
        result = screen_market(item, policy, now_utc=now_utc)
        if key is not None and counts[key] > 1:
            reasons = tuple(dict.fromkeys((*result.reason_codes, "DUPLICATE_MARKET_IDENTITY")))
            result = MarketScreenResult(
                venue_id=result.venue_id,
                symbol=result.symbol,
                status="REJECTED",
                reason_codes=reasons,
                spread_bps=result.spread_bps,
                market_eligible_for_research_screen=False,
            )
        results.append(result)
    return tuple(sorted(results, key=lambda item: (item.venue_id, item.symbol)))
