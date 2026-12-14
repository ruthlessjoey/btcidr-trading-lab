"""markets/providers/transport.py - the only module that can reach the network.

The live transport exists so the path can be reviewed, but no test and no fixture run calls it. Tests inject
deterministic transports. The pipeline uses this transport only when a caller explicitly declares
data_source='live' and passes no transport.

Public, read-only GET requests only: no keys, no login, no retries, no sleeping.
"""

TIMEOUT_SECONDS = 20
USER_AGENT = "btcidr-lab-market-data/0.4 (public read-only, no trading)"


class TransportFailure(Exception):
    """A transport could not return a body. Adapters map this to ProviderError with the same kind."""

    KINDS = ("rate_limited", "timeout", "unavailable")

    def __init__(self, kind, detail, status=None):
        if kind not in self.KINDS:
            raise ValueError(f"unknown transport failure kind {kind!r}")
        self.kind = kind
        self.detail = detail
        self.status = status
        super().__init__(f"{kind}: {detail}")


def live_transport(url):
    """One public GET. Returns the response body bytes. Maps every failure to TransportFailure."""
    import http.client
    import socket
    import urllib.error
    import urllib.request

    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
                                 method="GET")
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_SECONDS) as resp:
            status = getattr(resp, "status", 200)
            body = resp.read()
    except urllib.error.HTTPError as e:
        if e.code == 429:
            raise TransportFailure("rate_limited", "HTTP 429", 429)
        raise TransportFailure("unavailable", f"HTTP {e.code}", e.code)
    except (socket.timeout, TimeoutError) as e:
        raise TransportFailure("timeout", f"timed out: {e}")
    except urllib.error.URLError as e:
        if isinstance(e.reason, (socket.timeout, TimeoutError)):
            raise TransportFailure("timeout", f"timed out: {e.reason}")
        raise TransportFailure("unavailable", f"network error: {type(e.reason).__name__}")
    except (OSError, http.client.HTTPException) as e:
        # Connection resets, dropped sockets, TLS errors, truncated bodies. Reported, never allowed to escape.
        raise TransportFailure("unavailable", f"connection failed: {type(e).__name__}")
    if status != 200:
        raise TransportFailure("unavailable", f"HTTP {status}", status)
    return body


# Strict bounded Binance public market-data-only transport.
BINANCE_PUBLIC_MARKET_DATA_HOST = "data-api.binance.vision"
BINANCE_PUBLIC_MARKET_DATA_PATHS = frozenset({
    "/api/v3/exchangeInfo",
    "/api/v3/time",
    "/api/v3/ticker/24hr",
    "/api/v3/ticker/bookTicker",
    "/api/v3/klines",
})
BINANCE_PUBLIC_MAX_RESPONSE_BYTES = 4 * 1024 * 1024


def validate_binance_market_data_url(url):
    """Accept only fixed public Binance Spot market-data GET endpoints."""
    import json
    import re
    from urllib.parse import parse_qsl, urlsplit

    if not isinstance(url, str):
        raise ValueError("URL must be a string")
    parsed = urlsplit(url)
    if (parsed.scheme != "https" or parsed.hostname != BINANCE_PUBLIC_MARKET_DATA_HOST
            or parsed.username is not None or parsed.password is not None
            or parsed.port not in (None, 443) or parsed.fragment
            or parsed.path not in BINANCE_PUBLIC_MARKET_DATA_PATHS):
        raise ValueError("URL is outside the approved Binance public market-data boundary")
    pairs = parse_qsl(parsed.query, keep_blank_values=True, strict_parsing=True) if parsed.query else []
    names = [key for key, _ in pairs]
    if len(names) != len(set(names)):
        raise ValueError("duplicate query parameters are refused")
    params = dict(pairs)
    if parsed.path == "/api/v3/exchangeInfo":
        if params != {"permissions": "SPOT", "showPermissionSets": "false", "symbolStatus": "TRADING"}:
            raise ValueError("exchangeInfo must request only active SPOT metadata without permission-set expansion")
    elif parsed.path == "/api/v3/time":
        if params:
            raise ValueError("time endpoint does not accept query parameters")
    elif parsed.path in ("/api/v3/ticker/24hr", "/api/v3/ticker/bookTicker"):
        if set(params) != {"symbols"}:
            raise ValueError("ticker requests must use an explicit bounded symbol batch")
        try:
            symbols = json.loads(params["symbols"])
        except (TypeError, ValueError) as exc:
            raise ValueError("symbols must be a JSON array") from exc
        if not isinstance(symbols, list) or not 1 <= len(symbols) <= 100:
            raise ValueError("symbols batch must contain 1 to 100 entries")
        invalid_positions = [
            index for index, symbol in enumerate(symbols)
            if not isinstance(symbol, str) or (len(symbol) > 40 or re.fullmatch(r"[A-Z0-9]+(?:[._-][A-Z0-9]+)*", symbol) is None)
        ]
        if invalid_positions:
            raise ValueError(f"symbols batch has noncanonical identifiers at positions {invalid_positions[:5]}")
        duplicate_count = len(symbols) - len(set(symbols))
        if duplicate_count:
            raise ValueError(f"symbols batch contains {duplicate_count} duplicate identifiers")
    else:
        allowed = {"symbol", "interval", "limit", "startTime", "endTime"}
        if not {"symbol", "interval", "limit"}.issubset(params) or set(params) - allowed:
            raise ValueError("klines query must use the bounded daily-history contract")
        symbol = params["symbol"]
        if (len(symbol) > 40 or re.fullmatch(r"[A-Z0-9]+(?:[._-][A-Z0-9]+)*", symbol) is None
                or params["interval"] not in {"5m", "15m", "1h", "4h", "1d"}):
            raise ValueError("klines symbol or interval is outside the approved fixed-interval history contract")
        try:
            limit = int(params["limit"])
        except (TypeError, ValueError) as exc:
            raise ValueError("klines limit must be an integer") from exc
        if str(limit) != params["limit"] or not 1 <= limit <= 1000:
            raise ValueError("klines limit must be between 1 and 1000")
        for time_key in ("startTime", "endTime"):
            if time_key in params:
                try:
                    timestamp = int(params[time_key])
                except (TypeError, ValueError) as exc:
                    raise ValueError(f"klines {time_key} must be a nonnegative integer") from exc
                if str(timestamp) != params[time_key] or timestamp < 0:
                    raise ValueError(f"klines {time_key} must be a nonnegative integer")
        if "startTime" in params and "endTime" in params:
            if int(params["startTime"]) > int(params["endTime"]):
                raise ValueError("klines startTime must not exceed endTime")
    return url


def live_binance_market_data_transport(url, *, opener=None, max_bytes=BINANCE_PUBLIC_MAX_RESPONSE_BYTES):
    """One bounded unauthenticated GET to an exact Binance public market-data endpoint.

    Redirects are refused, the response host is revalidated, and response bodies
    above max_bytes are rejected. Tests may inject a deterministic opener.
    """
    import http.client
    import socket
    import urllib.error
    import urllib.request

    validate_binance_market_data_url(url)
    if isinstance(max_bytes, bool) or not isinstance(max_bytes, int) or not 1 <= max_bytes <= 8 * 1024 * 1024:
        raise ValueError("max_bytes must be an integer between 1 and 8 MiB")

    class _NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            return None

    req = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
        method="GET",
    )
    client = opener if opener is not None else urllib.request.build_opener(_NoRedirect()).open
    try:
        with client(req, timeout=TIMEOUT_SECONDS) as response:
            final_url = response.geturl() if callable(getattr(response, "geturl", None)) else url
            validate_binance_market_data_url(final_url)
            status = getattr(response, "status", 200)
            if status != 200:
                raise TransportFailure("unavailable", f"HTTP {status}", status)
            body = response.read(max_bytes + 1)
    except urllib.error.HTTPError as exc:
        if exc.code == 429:
            raise TransportFailure("rate_limited", "HTTP 429", 429) from exc
        raise TransportFailure("unavailable", f"HTTP {exc.code}", exc.code) from exc
    except (socket.timeout, TimeoutError) as exc:
        raise TransportFailure("timeout", "public market-data request timed out") from exc
    except urllib.error.URLError as exc:
        if isinstance(exc.reason, (socket.timeout, TimeoutError)):
            raise TransportFailure("timeout", "public market-data request timed out") from exc
        raise TransportFailure("unavailable", "public market-data network failure") from exc
    except (OSError, http.client.HTTPException) as exc:
        raise TransportFailure("unavailable", f"public market-data transport failure: {type(exc).__name__}") from exc

    if not isinstance(body, (bytes, bytearray)):
        raise TransportFailure("unavailable", "public market-data response was not bytes")
    if len(body) > max_bytes:
        from urllib.parse import urlsplit
        raise TransportFailure(
            "unavailable",
            f"public market-data response exceeded the configured byte limit at {urlsplit(url).path}",
        )
    return bytes(body)
