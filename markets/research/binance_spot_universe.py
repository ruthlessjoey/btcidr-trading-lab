"""Read-only Binance Spot universe scan; no persistence or execution.

The earliest available daily candle is used only as a conservative lower bound
on historical coverage, not as an asserted official listing date.
"""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import json
import re
from typing import Callable
from urllib.parse import urlencode

from markets.providers.transport import TransportFailure, live_binance_market_data_transport
from .portfolio_allocator import SUPPORTED_STRATEGIES
from .universe_admission import (
    MarketScreenResult,
    SpotMarketSnapshot,
    UniversePolicy,
    screen_market,
)


BASE_URL = "https://data-api.binance.vision"
EXCHANGE_INFO_URL = BASE_URL + "/api/v3/exchangeInfo?permissions=SPOT&showPermissionSets=false&symbolStatus=TRADING"
TIME_URL = BASE_URL + "/api/v3/time"
TICKER_24H_PATH = BASE_URL + "/api/v3/ticker/24hr"
BOOK_TICKER_PATH = BASE_URL + "/api/v3/ticker/bookTicker"
SYMBOL_BATCH_SIZE = 100

DEFAULT_POLICY = UniversePolicy(
    allowed_venues=("binance",),
    allowed_quote_assets=("USDT", "USDC"),
    excluded_base_assets=("USDT", "USDC", "BUSD", "FDUSD", "DAI", "TUSD", "USDP", "USDE"),
    excluded_base_suffixes=("UP", "DOWN", "BULL", "BEAR", "3L", "3S", "5L", "5S"),
    min_quote_volume_24h=Decimal("1000000"),
    min_trade_count_24h=1000,
    max_spread_bps=Decimal("50"),
    min_history_age_seconds=30 * 86400,
    max_snapshot_age_seconds=120,
    max_future_skew_seconds=5,
)
MAX_LISTING_PROBES = 200


@dataclass(frozen=True)
class UniverseScanReport:
    results: tuple[MarketScreenResult, ...]
    preliminary_candidates: int
    probed: int
    unprobed: int
    noncanonical_symbol_count: int
    started_at_utc: datetime
    completed_at_utc: datetime

    @property
    def eligible_count(self) -> int:
        return sum(item.market_eligible_for_research_screen for item in self.results)

    @property
    def rejection_counts(self) -> dict[str, int]:
        counts: Counter[str] = Counter()
        for item in self.results:
            counts.update(item.reason_codes)
        return dict(sorted(counts.items()))


def _decimal(value: object) -> Decimal | None:
    if isinstance(value, bool):
        return None
    try:
        result = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None
    return result if result.is_finite() else None


def _aware_utc(value: object) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("clock must return a timezone-aware datetime")
    return value.astimezone(timezone.utc)


def _json(fetch: Callable[[str], bytes], url: str):
    body = fetch(url)
    if not isinstance(body, (bytes, bytearray)):
        raise TypeError("market-data fetcher must return bytes")
    try:
        return json.loads(bytes(body).decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("Binance public market-data response was not valid UTF-8 JSON") from exc


def _index(rows: object, label: str) -> dict[str, dict]:
    if not isinstance(rows, list):
        raise ValueError(f"{label} response must be a list")
    indexed: dict[str, dict] = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError(f"{label} response contains a non-object row")
        symbol = row.get("symbol")
        if not isinstance(symbol, str) or not symbol or symbol != symbol.upper():
            raise ValueError(f"{label} response contains an invalid symbol")
        if symbol in indexed:
            raise ValueError(f"{label} response contains a duplicate symbol")
        indexed[symbol] = row
    return indexed


def _spread_bps(bid: Decimal, ask: Decimal) -> Decimal | None:
    if bid <= 0 or ask <= 0 or ask < bid:
        return None
    midpoint = (bid + ask) / Decimal("2")
    return ((ask - bid) / midpoint) * Decimal("10000")


def _valid_binance_symbol(value: object) -> bool:
    return (
        isinstance(value, str)
        and 2 <= len(value) <= 40
        and re.fullmatch(r"[A-Z0-9]+(?:[._-][A-Z0-9]+)*", value) is not None
    )


def _eligible_base(base: object, policy: UniversePolicy) -> bool:
    if not isinstance(base, str) or not base or base != base.upper():
        return False
    if base in policy.excluded_base_assets:
        return False
    return not any(base.endswith(suffix) for suffix in policy.excluded_base_suffixes)


def _milliseconds_datetime(value: object) -> datetime | None:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        return None
    try:
        return datetime.fromtimestamp(value / 1000, tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None


def _first_candle_time(raw: object) -> datetime | None:
    if not isinstance(raw, list) or not raw:
        return None
    row = raw[0]
    if not isinstance(row, list) or len(row) < 7:
        return None
    open_ms = row[0]
    if isinstance(open_ms, bool) or not isinstance(open_ms, int) or open_ms <= 0:
        return None
    try:
        return datetime.fromtimestamp(open_ms / 1000, tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None


def _rejected(symbol: str, reason: str) -> MarketScreenResult:
    return MarketScreenResult(
        venue_id="binance",
        symbol=symbol,
        status="REJECTED",
        reason_codes=(reason,),
        spread_bps=None,
        market_eligible_for_research_screen=False,
    )


def scan_binance_spot_universe(
    *,
    fetch: Callable[[str], bytes] = live_binance_market_data_transport,
    clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    policy: UniversePolicy = DEFAULT_POLICY,
    max_listing_probes: int = 200,
) -> UniverseScanReport:
    """Fetch current public spot metadata and screen a bounded, liquid shortlist.

    Only the top max_listing_probes preliminary candidates receive an earliest
    daily-candle lookup. All market records stay in memory and are not written.
    """
    if isinstance(max_listing_probes, bool) or not isinstance(max_listing_probes, int):
        raise ValueError("max_listing_probes must be an integer")
    if not 1 <= max_listing_probes <= MAX_LISTING_PROBES:
        raise ValueError(f"max_listing_probes must be between 1 and {MAX_LISTING_PROBES}")
    if not callable(fetch) or not callable(clock):
        raise TypeError("fetch and clock must be callable")

    started = _aware_utc(clock())
    exchange_info = _json(fetch, EXCHANGE_INFO_URL)
    if not isinstance(exchange_info, dict) or not isinstance(exchange_info.get("symbols"), list):
        raise ValueError("exchangeInfo response is missing its symbols list")
    eligible_metadata = []
    noncanonical_symbol_count = 0
    for meta in exchange_info["symbols"]:
        if not isinstance(meta, dict):
            continue
        symbol = meta.get("symbol")
        base = meta.get("baseAsset")
        quote = meta.get("quoteAsset")
        if (not isinstance(symbol, str) or symbol != symbol.upper()
                or not isinstance(base, str) or base != base.upper()
                or not isinstance(quote, str) or quote != quote.upper()):
            continue
        if meta.get("status") != "TRADING" or meta.get("isSpotTradingAllowed") is not True:
            continue
        if quote not in policy.allowed_quote_assets or not _eligible_base(base, policy):
            continue
        if not _valid_binance_symbol(symbol):
            noncanonical_symbol_count += 1
            continue
        eligible_metadata.append((symbol, base, quote))

    tickers: dict[str, dict] = {}
    books: dict[str, dict] = {}
    for offset in range(0, len(eligible_metadata), SYMBOL_BATCH_SIZE):
        batch = [row[0] for row in eligible_metadata[offset:offset + SYMBOL_BATCH_SIZE]]
        params = urlencode({"symbols": json.dumps(batch, separators=(",", ":"))})
        ticker_batch = _index(_json(fetch, f"{TICKER_24H_PATH}?{params}"), "24hr ticker")
        book_batch = _index(_json(fetch, f"{BOOK_TICKER_PATH}?{params}"), "book ticker")
        if set(ticker_batch) != set(batch) or set(book_batch) != set(batch):
            raise ValueError("Binance ticker batch did not return exactly the requested symbols")
        if set(tickers).intersection(ticker_batch) or set(books).intersection(book_batch):
            raise ValueError("duplicate symbol appeared across ticker batches")
        tickers.update(ticker_batch)
        books.update(book_batch)

    time_payload = _json(fetch, TIME_URL)
    server_now = _milliseconds_datetime(time_payload.get("serverTime") if isinstance(time_payload, dict) else None)
    if server_now is None:
        raise ValueError("Binance time response is missing a valid serverTime")
    if abs((started - server_now).total_seconds()) > 30:
        raise ValueError("Binance server time differs from the local clock by more than 30 seconds")

    candidates = []
    for symbol, base, quote in eligible_metadata:
        ticker = tickers[symbol]
        book = books[symbol]
        volume = _decimal(ticker.get("quoteVolume"))
        trades = ticker.get("count")
        bid = _decimal(book.get("bidPrice"))
        ask = _decimal(book.get("askPrice"))
        ticker_time = _milliseconds_datetime(ticker.get("closeTime"))
        if volume is None or volume < policy.min_quote_volume_24h:
            continue
        if isinstance(trades, bool) or not isinstance(trades, int) or trades < policy.min_trade_count_24h:
            continue
        if bid is None or ask is None or ticker_time is None:
            continue
        spread = _spread_bps(bid, ask)
        if spread is None or spread > policy.max_spread_bps:
            continue
        candidates.append((symbol, base, quote, volume, trades, bid, ask, ticker_time))

    candidates.sort(key=lambda item: (-item[3], item[0]))
    selected = candidates[:max_listing_probes]
    results: list[MarketScreenResult] = []

    for symbol, base, quote, volume, trades, bid, ask, ticker_time in selected:
        query = urlencode({"symbol": symbol, "interval": "1d", "startTime": 0, "limit": 1})
        url = f"{BASE_URL}/api/v3/klines?{query}"
        first_candle = _first_candle_time(_json(fetch, url))
        if first_candle is None:
            results.append(_rejected(symbol, "FIRST_AVAILABLE_CANDLE_UNAVAILABLE"))
            continue
        snapshot = SpotMarketSnapshot(
            venue_id="binance",
            symbol=symbol,
            base_asset=base,
            quote_asset=quote,
            instrument_type="spot",
            trading_status="TRADING",
            spot_trading_allowed=True,
            quote_volume_24h=volume,
            trade_count_24h=trades,
            bid_price=bid,
            ask_price=ask,
            first_available_candle_at_utc=first_candle,
            captured_at_utc=ticker_time,
        )
        results.append(screen_market(snapshot, policy, now_utc=server_now))

    completed = _aware_utc(clock())
    return UniverseScanReport(
        results=tuple(sorted(results, key=lambda item: (item.venue_id, item.symbol))),
        preliminary_candidates=len(candidates),
        probed=len(selected),
        unprobed=max(0, len(candidates) - len(selected)),
        noncanonical_symbol_count=noncanonical_symbol_count,
        started_at_utc=started,
        completed_at_utc=completed,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Read-only Binance Spot market universe screen")
    parser.add_argument("--max-listing-probes", type=int, default=200)
    args = parser.parse_args(argv)
    try:
        report = scan_binance_spot_universe(max_listing_probes=args.max_listing_probes)
    except TransportFailure as exc:
        print(json.dumps({
            "status": "SCAN_FAILED",
            "error_type": "TransportFailure",
            "kind": exc.kind,
            "http_status": exc.status,
            "detail": exc.detail,
        }, sort_keys=True))
        return 2
    except Exception as exc:
        print(json.dumps({
            "status": "SCAN_FAILED",
            "error_type": type(exc).__name__,
            "detail": str(exc)[:200],
        }, sort_keys=True))
        return 2
    print(json.dumps({
        "status": "SCAN_COMPLETE",
        "venue": "binance",
        "preliminary_candidates": report.preliminary_candidates,
        "probed": report.probed,
        "unprobed": report.unprobed,
        "noncanonical_symbol_count": report.noncanonical_symbol_count,
        "screen_pass_count": report.eligible_count,
        "rejection_counts": report.rejection_counts,
        "supported_strategy_families": len(SUPPORTED_STRATEGIES),
        "research_arm_capacity": report.eligible_count * len(SUPPORTED_STRATEGIES),
        "research_admitted": False,
        "paper_eligible": False,
        "execution_authorized": False,
        "raw_market_data_persisted": False,
        "symbol_list_emitted": False,
    }, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
