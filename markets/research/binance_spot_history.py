"""Bounded, in-memory Binance Spot daily candle retrieval.

Only unauthenticated public REST GETs to data-api.binance.vision are used.
Raw candles remain in memory; this module does not persist or print them.
Historical REST API use remains subject to Binance API Market Data Terms and
the Binance Terms of Use. This is not the data.binance.vision archive service.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
from decimal import Decimal, InvalidOperation
import json
import re
from typing import Callable
from urllib.parse import urlencode

from ..candles import Candle
from ..providers.transport import live_binance_market_data_transport


BASE_URL = "https://data-api.binance.vision"
TIME_URL = BASE_URL + "/api/v3/time"
KLINES_URL = BASE_URL + "/api/v3/klines"
DAILY_INTERVAL_SECONDS = 86400
DAILY_INTERVAL_MILLISECONDS = DAILY_INTERVAL_SECONDS * 1000
MAX_HISTORY_SYMBOLS = 200
DEFAULT_DAILY_CANDLE_LIMIT = 500
MAX_DAILY_CANDLE_LIMIT = 1000
MIN_CLOSED_CANDLES = 21
_SYMBOL_RE = re.compile(r"[A-Z0-9]+(?:[._-][A-Z0-9]+)*\Z")


@dataclass(frozen=True)
class SymbolDailyHistory:
    symbol: str
    candles: tuple[Candle, ...]
    accepted: bool
    reason_code: str | None


@dataclass(frozen=True)
class DailyHistoryReport:
    histories: tuple[SymbolDailyHistory, ...]
    requested_symbols: int
    server_time_utc: datetime
    dataset_sha256: str

    @property
    def accepted_symbols(self) -> int:
        return sum(item.accepted for item in self.histories)

    @property
    def rejected_symbols(self) -> int:
        return self.requested_symbols - self.accepted_symbols

    @property
    def total_closed_candles(self) -> int:
        return sum(len(item.candles) for item in self.histories if item.accepted)


def _json(fetch: Callable[[str], bytes], url: str):
    body = fetch(url)
    if not isinstance(body, (bytes, bytearray)):
        raise TypeError("market-data fetcher must return bytes")
    try:
        return json.loads(bytes(body).decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        raise ValueError("Binance daily history response was not bounded UTF-8 JSON") from exc


def _decimal(value: object, field: str) -> Decimal:
    if isinstance(value, bool):
        raise ValueError(f"{field} must be a finite decimal")
    try:
        result = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be a finite decimal") from exc
    if not result.is_finite():
        raise ValueError(f"{field} must be a finite decimal")
    return result


def _parse_rows(raw: object, limit: int) -> tuple[tuple[int, int, Decimal, Decimal, Decimal, Decimal, Decimal], ...]:
    if not isinstance(raw, list) or len(raw) > limit:
        raise ValueError("klines response must be a bounded array")
    parsed = []
    previous_open_ms = None
    for row in raw:
        if not isinstance(row, list) or len(row) != 12:
            raise ValueError("each Binance kline row must contain exactly 12 fields")
        open_ms, close_ms = row[0], row[6]
        if (isinstance(open_ms, bool) or not isinstance(open_ms, int)
                or isinstance(close_ms, bool) or not isinstance(close_ms, int)
                or open_ms <= 0 or close_ms <= open_ms):
            raise ValueError("kline timestamps must be positive integer milliseconds")
        if open_ms % DAILY_INTERVAL_MILLISECONDS != 0:
            raise ValueError("daily kline open time is not aligned to UTC midnight")
        if close_ms != open_ms + DAILY_INTERVAL_MILLISECONDS - 1:
            raise ValueError("daily kline close time does not match its fixed interval")
        if previous_open_ms is not None and open_ms <= previous_open_ms:
            raise ValueError("daily klines must be strictly chronological")
        previous_open_ms = open_ms
        parsed.append((
            open_ms, close_ms,
            _decimal(row[1], "open"), _decimal(row[2], "high"),
            _decimal(row[3], "low"), _decimal(row[4], "close"),
            _decimal(row[5], "volume"),
        ))
    return tuple(parsed)


def fetch_binance_spot_daily_history(
    symbols: tuple[str, ...] | list[str],
    *,
    limit: int = DEFAULT_DAILY_CANDLE_LIMIT,
    fetch: Callable[[str], bytes] = live_binance_market_data_transport,
) -> DailyHistoryReport:
    """Fetch up to 1000 closed daily candles per symbol, in memory only.

    Missing daily intervals are rejected rather than imputed. The currently
    forming UTC daily candle is excluded using Binance server time fetched
    after all kline responses. Network/HTTP failures abort the batch; malformed
    individual symbol histories are recorded as rejected.
    """
    if isinstance(symbols, (str, bytes)) or not isinstance(symbols, (tuple, list)):
        raise TypeError("symbols must be a tuple or list")
    if not 1 <= len(symbols) <= MAX_HISTORY_SYMBOLS:
        raise ValueError(f"symbols must contain 1 to {MAX_HISTORY_SYMBOLS} entries")
    if len(set(symbols)) != len(symbols):
        raise ValueError("symbols must be unique")
    if any(not isinstance(symbol, str) or _SYMBOL_RE.fullmatch(symbol) is None or len(symbol) > 40 for symbol in symbols):
        raise ValueError("every symbol must be a canonical uppercase Binance identifier")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= MAX_DAILY_CANDLE_LIMIT:
        raise ValueError(f"limit must be an integer between 1 and {MAX_DAILY_CANDLE_LIMIT}")
    if not callable(fetch):
        raise TypeError("fetch must be callable")

    parsed_by_symbol: dict[str, tuple] = {}
    rejected: dict[str, str] = {}
    for symbol in symbols:
        query = urlencode({"symbol": symbol, "interval": "1d", "limit": limit})
        url = f"{KLINES_URL}?{query}"
        try:
            parsed_by_symbol[symbol] = _parse_rows(_json(fetch, url), limit)
        except (TypeError, ValueError, OverflowError):
            rejected[symbol] = "MALFORMED_OR_IRREGULAR_HISTORY"

    time_payload = _json(fetch, TIME_URL)
    server_ms = time_payload.get("serverTime") if isinstance(time_payload, dict) else None
    if isinstance(server_ms, bool) or not isinstance(server_ms, int) or server_ms <= 0:
        raise ValueError("Binance server time response is invalid")
    server_time = datetime.fromtimestamp(server_ms / 1000, tz=timezone.utc)

    histories: list[SymbolDailyHistory] = []
    for symbol in symbols:
        if symbol in rejected:
            histories.append(SymbolDailyHistory(symbol, (), False, rejected[symbol]))
            continue
        rows = parsed_by_symbol[symbol]
        closed = tuple(row for row in rows if row[1] < server_ms)
        if len(closed) < MIN_CLOSED_CANDLES:
            histories.append(SymbolDailyHistory(symbol, (), False, "INSUFFICIENT_CLOSED_HISTORY"))
            continue
        if any(
            closed[index][0] - closed[index - 1][0] != DAILY_INTERVAL_MILLISECONDS
            for index in range(1, len(closed))
        ):
            histories.append(SymbolDailyHistory(symbol, (), False, "MISSING_OR_IRREGULAR_DAILY_CANDLES"))
            continue
        candles = tuple(
            Candle(
                open_time_s=open_ms // 1000,
                open=float(open_),
                high=float(high),
                low=float(low),
                close=float(close),
                volume=float(volume),
            )
            for open_ms, _, open_, high, low, close, volume in closed
        )
        histories.append(SymbolDailyHistory(symbol, candles, True, None))

    digest_payload = [
        {
            "symbol": item.symbol,
            "candles": [candle.to_dict() for candle in item.candles],
            "accepted": item.accepted,
            "reason_code": item.reason_code,
        }
        for item in histories
    ]
    canonical = json.dumps(digest_payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)
    dataset_digest = sha256(canonical.encode("utf-8")).hexdigest()
    return DailyHistoryReport(
        histories=tuple(histories),
        requested_symbols=len(symbols),
        server_time_utc=server_time,
        dataset_sha256=dataset_digest,
    )
