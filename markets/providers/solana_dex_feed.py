"""Bounded, unauthenticated GET adapters for Solana DEX public market data."""
from __future__ import annotations

import json
import math
import random
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

DEXSCREENER_PAIR_URL = "https://api.dexscreener.com/latest/dex/pairs/solana/{pool_address}"
GECKOTERMINAL_OHLCV_URL = "https://api.geckoterminal.com/api/v2/networks/solana/pools/{pool_address}/ohlcv/minute"
MAX_RESPONSE_BYTES = 4 * 1024 * 1024
CANDLE_SECONDS = 300
GECKOTERMINAL_MIN_INTERVAL_SECONDS = 3.5  # <=17 requests/minute
GECKOTERMINAL_MAX_RETRIES = 3
DEXSCREENER_MAX_RETRIES = 2
ALLOWED_HOSTS = frozenset({"api.dexscreener.com", "api.geckoterminal.com"})


class SolanaDexFeedError(RuntimeError):
    """Public DEX data is unavailable, invalid, stale, or mismatched."""


class StaleCandleDataError(SolanaDexFeedError):
    """Completed candle history exists, but its latest close is too old."""

    def __init__(self, *, completed_candle_count: int, latest_completed_close_utc: datetime, age_seconds: float):
        self.completed_candle_count = completed_candle_count
        self.latest_completed_close_utc = latest_completed_close_utc
        self.age_seconds = age_seconds
        super().__init__(f"Latest completed candle is stale or future-dated ({age_seconds:.0f}s old)")


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


@dataclass(frozen=True)
class PoolMarketSnapshot:
    canonical_symbol: str
    pool_address: str
    mark_price_usd: float
    liquidity_usd: float
    volume_24h_usd: float
    observed_at_utc: datetime
    base_token_address: str
    quote_token_address: str
    dex: str
    source: str = "dexscreener"
    eligibility_reasons: tuple[str, ...] = ()


@dataclass(frozen=True)
class CandleBar:
    timestamp_utc: datetime
    open: float
    high: float
    low: float
    close: float
    volume_usd: float


def _number(value, field: str, *, allow_zero: bool = False) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise SolanaDexFeedError(f"{field} is not numeric") from exc
    if not math.isfinite(result) or (result < 0 if allow_zero else result <= 0):
        raise SolanaDexFeedError(f"{field} is not finite and in range")
    return result


class SolanaDexFeed:
    """Only fixed HTTPS hosts, GET, no credentials, redirects refused, bounded response bodies."""

    def __init__(self, timeout_seconds: float = 10.0):
        if not math.isfinite(timeout_seconds) or not 0 < timeout_seconds <= 30:
            raise ValueError("timeout_seconds must be in (0, 30]")
        self.timeout_seconds = timeout_seconds
        self._opener = build_opener(_NoRedirect())
        self._last_gecko_request_monotonic = 0.0

    def close(self):
        return None

    def _get_json(self, url: str, params: dict | None = None) -> dict:
        if params:
            url = f"{url}?{urlencode(params)}"
        parsed = urlsplit(url)
        if parsed.scheme != "https" or parsed.hostname not in ALLOWED_HOSTS or parsed.username or parsed.password:
            raise SolanaDexFeedError("Request URL is outside the fixed HTTPS provider allowlist")
        is_gecko = parsed.hostname == "api.geckoterminal.com"
        if is_gecko:
            elapsed = time.monotonic() - self._last_gecko_request_monotonic
            if elapsed < GECKOTERMINAL_MIN_INTERVAL_SECONDS:
                time.sleep(GECKOTERMINAL_MIN_INTERVAL_SECONDS - elapsed)
        req = Request(url, headers={"Accept":"application/json", "User-Agent":"TMM-PaperRunner/1.0 (public read-only)"}, method="GET")
        body = None
        retry_limit = GECKOTERMINAL_MAX_RETRIES if is_gecko else DEXSCREENER_MAX_RETRIES
        for attempt in range(retry_limit + 1):
            try:
                if is_gecko:
                    self._last_gecko_request_monotonic = time.monotonic()
                with self._opener.open(req, timeout=self.timeout_seconds) as response:
                    if response.geturl() != url:
                        raise SolanaDexFeedError("Provider redirected the request; redirects are refused")
                    body = response.read(MAX_RESPONSE_BYTES + 1)
                break
            except HTTPError as exc:
                if exc.code == 429 and attempt < retry_limit:
                    retry_after = exc.headers.get("Retry-After") if exc.headers else None
                    try:
                        delay = float(retry_after)
                    except (TypeError, ValueError):
                        delay = min(30.0, 2.0 ** attempt + random.uniform(0.0, 0.5))
                    minimum_delay = GECKOTERMINAL_MIN_INTERVAL_SECONDS if is_gecko else 2.0
                    time.sleep(max(minimum_delay, min(delay, 30.0)))
                    continue
                raise SolanaDexFeedError(f"Provider {parsed.hostname} returned HTTP {exc.code}") from exc
            except (URLError, TimeoutError, OSError) as exc:
                raise SolanaDexFeedError(f"Provider request failed: {type(exc).__name__}") from exc
        if body is None:
            raise SolanaDexFeedError("Provider request exhausted its retry budget")
        if not body or len(body) > MAX_RESPONSE_BYTES:
            raise SolanaDexFeedError("Provider response is empty or exceeds 4 MiB")
        try:
            payload = json.loads(body.decode("utf-8", errors="strict"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise SolanaDexFeedError("Provider response is not valid UTF-8 JSON") from exc
        if not isinstance(payload, dict):
            raise SolanaDexFeedError("Provider JSON root must be an object")
        return payload

    def fetch_pool_metrics_batch(self, pools: list[dict]) -> dict[str, PoolMarketSnapshot]:
        """Fetch exact approved Solana pair snapshots in batches of at most 30."""
        if not isinstance(pools, list) or not pools:
            raise SolanaDexFeedError("At least one approved pool is required")
        by_address = {}
        for pool in pools:
            if not isinstance(pool, dict):
                raise SolanaDexFeedError("Pool batch entries must be objects")
            required = ("m6_listing", "pool_address", "dex", "base_token_address",
                        "quote_token_address", "min_liquidity_usd", "min_volume_24h_usd")
            if any(not isinstance(pool.get(k), str) or not pool[k].strip() for k in required[:5]):
                raise SolanaDexFeedError("Pool batch identity fields must be non-empty strings")
            address = pool["pool_address"]
            if address in by_address:
                raise SolanaDexFeedError("Duplicate pool address in approved batch")
            by_address[address] = pool
        addresses = list(by_address)
        snapshots = {}
        for offset in range(0, len(addresses), 30):
            batch = addresses[offset:offset + 30]
            path = "https://api.dexscreener.com/latest/dex/pairs/solana/" + ",".join(batch)
            payload = self._get_json(path)
            pairs = payload.get("pairs")
            if not isinstance(pairs, list):
                raise SolanaDexFeedError("DEX Screener response has no pairs list")
            grouped = {}
            for pair in pairs:
                if isinstance(pair, dict) and pair.get("chainId") == "solana":
                    grouped.setdefault(pair.get("pairAddress"), []).append(pair)
            for address in batch:
                pool = by_address[address]
                matches = grouped.get(address, [])
                if len(matches) != 1:
                    raise SolanaDexFeedError("Exact Solana pool address was not returned uniquely")
                pair = matches[0]
                base, quote = pair.get("baseToken") or {}, pair.get("quoteToken") or {}
                if not isinstance(base, dict) or not isinstance(quote, dict):
                    raise SolanaDexFeedError("DEX Screener token identity is malformed")
                if str(pair.get("dexId", "")).lower() != pool["dex"].lower():
                    raise SolanaDexFeedError("DEX mismatch")
                if base.get("address") != pool["base_token_address"] or quote.get("address") != pool["quote_token_address"]:
                    raise SolanaDexFeedError("Pool token mint mismatch")
                price = _number(pair.get("priceUsd"), "priceUsd")
                liquidity = _number((pair.get("liquidity") or {}).get("usd"), "liquidity.usd")
                volume = _number((pair.get("volume") or {}).get("h24"), "volume.h24", allow_zero=True)
                minimum_liquidity = _number(pool["min_liquidity_usd"], "minimum liquidity")
                minimum_volume = _number(pool["min_volume_24h_usd"], "minimum 24h volume", allow_zero=True)
                reasons = []
                if liquidity < minimum_liquidity:
                    reasons.append("MIN_LIQUIDITY_USD")
                if volume < minimum_volume:
                    reasons.append("MIN_VOLUME_24H_USD")
                snapshots[address] = PoolMarketSnapshot(
                    pool["m6_listing"], address, price, liquidity, volume,
                    datetime.now(timezone.utc), pool["base_token_address"],
                    pool["quote_token_address"], str(pair["dexId"]).lower(),
                    eligibility_reasons=tuple(reasons),
                )
        if set(snapshots) != set(addresses):
            raise SolanaDexFeedError("DEX Screener batch did not return every approved pool")
        return snapshots

    def fetch_pool_metrics(
        self, canonical_symbol: str, pool_address: str,
        min_liquidity_usd: float, min_volume_24h_usd: float, *,
        expected_dex: str, expected_base_mint: str, expected_quote_mint: str,
    ) -> PoolMarketSnapshot:
        pool = {
            "m6_listing": canonical_symbol, "pool_address": pool_address,
            "min_liquidity_usd": str(min_liquidity_usd),
            "min_volume_24h_usd": str(min_volume_24h_usd),
            "dex": expected_dex, "base_token_address": expected_base_mint,
            "quote_token_address": expected_quote_mint,
        }
        return self.fetch_pool_metrics_batch([pool])[pool_address]

    def fetch_5m_candles(
        self, pool_address: str, *, base_token_address: str,
        limit: int = 60, max_age_seconds: int = 900,
        now_utc: datetime | None = None,
    ) -> list[CandleBar]:
        if isinstance(limit, bool) or not isinstance(limit, int) or not 24 <= limit <= 1000:
            raise ValueError("limit must be an integer between 24 and 1000")
        if isinstance(max_age_seconds, bool) or not isinstance(max_age_seconds, int) or max_age_seconds < 0:
            raise ValueError("max_age_seconds must be a nonnegative integer")
        if not isinstance(base_token_address, str) or not base_token_address.strip():
            raise ValueError("base_token_address must be a non-empty string")
        now = (now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)
        payload = self._get_json(
            GECKOTERMINAL_OHLCV_URL.format(pool_address=pool_address),
            {"aggregate":5, "limit":limit, "currency":"usd", "token":base_token_address},
        )
        rows = ((payload.get("data") or {}).get("attributes") or {}).get("ohlcv_list")
        if not isinstance(rows, list) or len(rows) < 24:
            raise SolanaDexFeedError("GeckoTerminal returned fewer than 24 OHLCV rows")
        try:
            ordered = sorted(rows, key=lambda r: int(r[0]) if isinstance(r, list) and r else -1)
        except (TypeError, ValueError, OverflowError) as exc:
            raise SolanaDexFeedError("Malformed OHLCV timestamps") from exc
        bars: list[CandleBar] = []
        previous = None
        for index, row in enumerate(ordered):
            if not isinstance(row, list) or len(row) < 6:
                raise SolanaDexFeedError(f"Malformed OHLCV row {index}")
            try:
                open_s = int(row[0])
            except (TypeError, ValueError, OverflowError) as exc:
                raise SolanaDexFeedError(f"Invalid timestamp at OHLCV row {index}") from exc
            if open_s < 0 or (previous is not None and open_s <= previous):
                raise SolanaDexFeedError("Candle timestamps must be strictly increasing")
            previous = open_s
            stamp = datetime.fromtimestamp(open_s, tz=timezone.utc)
            if stamp + timedelta(seconds=CANDLE_SECONDS) > now:
                continue
            values = [
                _number(row[1], f"candle[{index}].open"),
                _number(row[2], f"candle[{index}].high"),
                _number(row[3], f"candle[{index}].low"),
                _number(row[4], f"candle[{index}].close"),
                _number(row[5], f"candle[{index}].volume", allow_zero=True),
            ]
            opn, high, low, close, volume = values
            if high < max(opn, close, low) or low > min(opn, close, high):
                raise SolanaDexFeedError(f"Invalid OHLC bounds at row {index}")
            bars.append(CandleBar(stamp, opn, high, low, close, volume))
        if len(bars) < 24:
            raise SolanaDexFeedError("Fewer than 24 completed candles are available")
        latest_close = (bars[-1].timestamp_utc + timedelta(seconds=CANDLE_SECONDS)).astimezone(timezone.utc)
        age = (now - latest_close).total_seconds()
        if age < 0:
            raise SolanaDexFeedError(f"Latest completed candle is stale or future-dated ({age:.0f}s old)")
        if age > max_age_seconds:
            raise StaleCandleDataError(
                completed_candle_count=len(bars),
                latest_completed_close_utc=latest_close,
                age_seconds=age,
            )
        return bars
