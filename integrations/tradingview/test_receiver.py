import json
import tempfile
import time
import unittest
from pathlib import Path

from integrations.tradingview.receiver import AlertRejected, store_alert, validate_alert


SECRET = "test-only-secret-value-that-is-at-least-32-chars"
SYMBOLS = {"BINANCE:BTCUSDT"}
NOW = 1_800_000_000_000


def payload(**overrides):
    result = {
        "secret": SECRET,
        "event_id": "BINANCE:BTCUSDT|5|1800000000000|BUY",
        "symbol": "BINANCE:BTCUSDT",
        "action": "BUY",
        "timeframe": "5",
        "timestamp_ms": NOW,
        "price": 90000.0,
        "market_type": "spot",
        "strategy": "TMM_TV_EMA_RSI_V1",
    }
    result.update(overrides)
    return result


class TradingViewReceiverTests(unittest.TestCase):
    def test_accepts_allowlisted_spot_buy_and_removes_secret(self):
        result = validate_alert(payload(), expected_secret=SECRET, allowed_symbols=SYMBOLS, now_ms=NOW)
        self.assertEqual(result["action"], "BUY")
        self.assertNotIn("secret", result)
        self.assertEqual(len(result["payload_sha256"]), 64)

    def test_accepts_exit_but_rejects_other_actions(self):
        self.assertEqual(validate_alert(payload(action="EXIT"), expected_secret=SECRET,
                                         allowed_symbols=SYMBOLS, now_ms=NOW)["action"], "EXIT")
        for action in ("SELL", "SHORT", "OPEN_SHORT", "CANCEL"):
            with self.subTest(action=action), self.assertRaises(AlertRejected):
                validate_alert(payload(action=action), expected_secret=SECRET,
                               allowed_symbols=SYMBOLS, now_ms=NOW)

    def test_rejects_bad_secret(self):
        with self.assertRaises(AlertRejected):
            validate_alert(payload(secret="x" * 40), expected_secret=SECRET,
                           allowed_symbols=SYMBOLS, now_ms=NOW)

    def test_rejects_unlisted_symbol_and_derivative_market(self):
        for change in ({"symbol": "BINANCE:BTCUSDT.P"}, {"market_type": "perpetual"}):
            with self.subTest(change=change), self.assertRaises(AlertRejected):
                validate_alert(payload(**change), expected_secret=SECRET,
                               allowed_symbols=SYMBOLS, now_ms=NOW)

    def test_rejects_stale_future_and_invalid_prices(self):
        for change in ({"timestamp_ms": NOW - 120_001}, {"timestamp_ms": NOW + 120_001},
                       {"price": 0}, {"price": float("nan")}, {"price": True}):
            with self.subTest(change=change), self.assertRaises(AlertRejected):
                validate_alert(payload(**change), expected_secret=SECRET,
                               allowed_symbols=SYMBOLS, now_ms=NOW)

    def test_rejects_non_string_action_and_timeframe(self):
        for change in ({"action": []}, {"timeframe": []}):
            with self.subTest(change=change), self.assertRaises(AlertRejected):
                validate_alert(payload(**change), expected_secret=SECRET,
                               allowed_symbols=SYMBOLS, now_ms=NOW)

    def test_rejects_unknown_or_extra_fields(self):
        with self.assertRaises(AlertRejected):
            validate_alert(payload(extra="no"), expected_secret=SECRET,
                           allowed_symbols=SYMBOLS, now_ms=NOW)

    def test_inbox_is_idempotent_and_does_not_store_secret(self):
        alert = validate_alert(payload(), expected_secret=SECRET, allowed_symbols=SYMBOLS, now_ms=NOW)
        with tempfile.TemporaryDirectory() as directory:
            db_path = str(Path(directory) / "inbox.sqlite3")
            self.assertTrue(store_alert(db_path, alert))
            self.assertFalse(store_alert(db_path, alert))
            import sqlite3
            with sqlite3.connect(db_path) as db:
                row = db.execute("SELECT payload_json, status FROM tradingview_alert_inbox").fetchone()
            self.assertNotIn(SECRET, row[0])
            self.assertEqual(row[1], "PENDING_REVIEW")


if __name__ == "__main__":
    unittest.main()
