"""Fail-closed TradingView webhook inbox. This module never places or simulates orders.

Accepted alerts are persisted for a separate, explicitly reviewed PAPER consumer.
LIVE execution is not implemented here.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import math
import os
import sqlite3
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

MAX_BODY_BYTES = 16_384
MAX_CLOCK_SKEW_MS = 120_000
ALLOWED_ACTIONS = {"BUY", "EXIT"}
ALLOWED_TIMEFRAMES = {"1", "3", "5", "15", "30", "60", "120", "240", "D", "W"}


class AlertRejected(ValueError):
    """TradingView alert did not satisfy the strict PAPER inbox contract."""


def validate_alert(
    payload: Any,
    *,
    expected_secret: str,
    allowed_symbols: set[str],
    now_ms: int | None = None,
) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise AlertRejected("payload must be a JSON object")
    required = {"secret", "event_id", "symbol", "action", "timeframe", "timestamp_ms",
                "price", "market_type", "strategy"}
    if set(payload) != required:
        raise AlertRejected("payload fields do not match the versioned contract")
    supplied_secret = payload.get("secret")
    if not isinstance(expected_secret, str) or len(expected_secret) < 32:
        raise AlertRejected("server webhook secret is not configured safely")
    if not isinstance(supplied_secret, str) or not hmac.compare_digest(
        supplied_secret.encode("utf-8"), expected_secret.encode("utf-8")
    ):
        raise AlertRejected("authentication failed")
    event_id = payload.get("event_id")
    if not isinstance(event_id, str) or not 1 <= len(event_id) <= 160:
        raise AlertRejected("invalid event_id")
    symbol = payload.get("symbol")
    if not isinstance(symbol, str) or symbol not in allowed_symbols:
        raise AlertRejected("symbol is not on the server-side spot allowlist")
    if payload.get("market_type") != "spot":
        raise AlertRejected("only explicitly allowlisted spot markets are accepted")
    action = payload.get("action")
    if not isinstance(action, str) or action not in ALLOWED_ACTIONS:
        raise AlertRejected("only BUY and EXIT alerts are accepted")
    timeframe = payload.get("timeframe")
    if not isinstance(timeframe, str) or timeframe not in ALLOWED_TIMEFRAMES:
        raise AlertRejected("timeframe is not permitted")
    if not isinstance(payload.get("strategy"), str) or payload["strategy"] != "TMM_TV_EMA_RSI_V1":
        raise AlertRejected("unknown strategy identity")
    timestamp = payload.get("timestamp_ms")
    if isinstance(timestamp, bool) or not isinstance(timestamp, int):
        raise AlertRejected("timestamp_ms must be an integer")
    current = int(time.time() * 1000) if now_ms is None else now_ms
    if abs(current - timestamp) > MAX_CLOCK_SKEW_MS:
        raise AlertRejected("alert timestamp is stale or from the future")
    price = payload.get("price")
    if isinstance(price, bool) or not isinstance(price, (int, float)) or not math.isfinite(price) or price <= 0:
        raise AlertRejected("price must be a finite positive number")
    clean = {key: value for key, value in payload.items() if key != "secret"}
    clean["payload_sha256"] = hashlib.sha256(
        json.dumps(clean, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    ).hexdigest()
    return clean


def store_alert(db_path: str, alert: dict[str, Any]) -> bool:
    os.makedirs(os.path.dirname(db_path) or ".", exist_ok=True)
    with sqlite3.connect(db_path, timeout=10) as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS tradingview_alert_inbox (
                event_id TEXT PRIMARY KEY,
                received_at_ms INTEGER NOT NULL,
                payload_json TEXT NOT NULL,
                payload_sha256 TEXT NOT NULL,
                status TEXT NOT NULL CHECK(status = 'PENDING_REVIEW')
            )
        """)
        cursor = db.execute(
            "INSERT OR IGNORE INTO tradingview_alert_inbox "
            "(event_id, received_at_ms, payload_json, payload_sha256, status) "
            "VALUES (?, ?, ?, ?, 'PENDING_REVIEW')",
            (alert["event_id"], int(time.time() * 1000),
             json.dumps(alert, sort_keys=True, separators=(",", ":"), allow_nan=False),
             alert["payload_sha256"]),
        )
        return cursor.rowcount == 1


class WebhookHandler(BaseHTTPRequestHandler):
    server_version = "TMMTradingViewInbox/1.0"

    def do_POST(self) -> None:
        if self.path != "/webhook/tradingview":
            self._reply(404, {"status": "not_found"})
            return
        try:
            raw_length = self.headers.get("Content-Length", "")
            if not raw_length.isdigit() or int(raw_length) <= 0 or int(raw_length) > MAX_BODY_BYTES:
                raise AlertRejected("invalid or oversized request body")
            raw = self.rfile.read(int(raw_length))
            payload = json.loads(raw.decode("utf-8"))
            alert = validate_alert(
                payload,
                expected_secret=self.server.webhook_secret,  # type: ignore[attr-defined]
                allowed_symbols=self.server.allowed_symbols,  # type: ignore[attr-defined]
            )
            inserted = store_alert(self.server.db_path, alert)  # type: ignore[attr-defined]
            self._reply(202, {"status": "accepted_pending_review" if inserted else "duplicate_ignored"})
        except (AlertRejected, UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
            self._reply(400, {"status": "rejected", "reason": str(exc)})
        except Exception:
            # Do not leak payloads, secrets, paths, or exception details to callers.
            self._reply(500, {"status": "inbox_error"})

    def do_GET(self) -> None:
        self._reply(405, {"status": "method_not_allowed"})

    def log_message(self, fmt: str, *args: object) -> None:
        # Avoid logging request bodies, query strings, or authentication material.
        super().log_message("%s", "request handled")

    def _reply(self, status: int, body: dict[str, str]) -> None:
        encoded = json.dumps(body, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)


def main() -> None:
    secret = os.environ.get("TMM_TV_WEBHOOK_SECRET", "")
    symbols = {item.strip() for item in os.environ.get("TMM_TV_ALLOWED_SYMBOLS", "").split(",") if item.strip()}
    if len(secret) < 32 or not symbols:
        raise SystemExit("Set a 32+ character TMM_TV_WEBHOOK_SECRET and exact TMM_TV_ALLOWED_SYMBOLS.")
    server = ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORT", "8080"))), WebhookHandler)
    server.webhook_secret = secret  # type: ignore[attr-defined]
    server.allowed_symbols = symbols  # type: ignore[attr-defined]
    server.db_path = os.environ.get("TMM_TV_INBOX_DB", "data/tradingview_inbox.sqlite3")  # type: ignore[attr-defined]
    server.serve_forever()


if __name__ == "__main__":
    main()
