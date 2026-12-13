from __future__ import annotations

import json
import unittest
from urllib.parse import parse_qs, urlsplit

from markets.research.binance_spot_history import (
    DAILY_INTERVAL_MILLISECONDS,
    fetch_binance_spot_daily_history,
    fetch_binance_spot_history,
)


BASE_OPEN_MS = 1700000000000
BASE_OPEN_MS -= BASE_OPEN_MS % DAILY_INTERVAL_MILLISECONDS


def kline(index, close_ms_adjust=0):
    return kline_interval(index, DAILY_INTERVAL_MILLISECONDS, close_ms_adjust)


def kline_interval(index, interval_ms, close_ms_adjust=0):
    base = BASE_OPEN_MS - BASE_OPEN_MS % interval_ms
    open_ms = base + index * interval_ms
    return [
        open_ms, "100", "102", "99", "101", "1234",
        open_ms + interval_ms - 1 + close_ms_adjust,
        "100000", 500, "600", "50000", "0",
    ]


class BinanceSpotHistoryTests(unittest.TestCase):
    def test_fetches_bounded_closed_daily_candles_in_memory(self):
        seen = []
        rows = [kline(index) for index in range(30)]

        def fetch(url):
            seen.append(url)
            if url.endswith("/api/v3/time"):
                return json.dumps({"serverTime": BASE_OPEN_MS + 31 * DAILY_INTERVAL_MILLISECONDS}).encode()
            query = parse_qs(urlsplit(url).query)
            self.assertEqual(query["interval"], ["1d"])
            self.assertEqual(query["limit"], ["30"])
            return json.dumps(rows).encode()

        result = fetch_binance_spot_daily_history(["BTCUSDT"], limit=30, fetch=fetch)
        self.assertEqual(result.requested_symbols, 1)
        self.assertEqual(result.accepted_symbols, 1)
        self.assertEqual(result.total_closed_candles, 30)
        self.assertEqual(len(result.histories[0].candles), 30)
        self.assertEqual(result.histories[0].candles[0].open_time_s, BASE_OPEN_MS // 1000)
        self.assertEqual(len(result.dataset_sha256), 64)
        self.assertEqual(len(seen), 2)

    def test_drops_the_currently_forming_daily_candle(self):
        rows = [kline(index) for index in range(22)]

        def fetch(url):
            if url.endswith("/api/v3/time"):
                return json.dumps({"serverTime": BASE_OPEN_MS + 21 * DAILY_INTERVAL_MILLISECONDS + 1000}).encode()
            return json.dumps(rows).encode()

        result = fetch_binance_spot_daily_history(["BTCUSDT"], limit=22, fetch=fetch)
        self.assertEqual(result.accepted_symbols, 1)
        self.assertEqual(result.total_closed_candles, 21)

    def test_rejects_gaps_instead_of_imputing_daily_candles(self):
        rows = [kline(index) for index in range(25)]
        rows.pop(10)

        def fetch(url):
            if url.endswith("/api/v3/time"):
                return json.dumps({"serverTime": BASE_OPEN_MS + 26 * DAILY_INTERVAL_MILLISECONDS}).encode()
            return json.dumps(rows).encode()

        result = fetch_binance_spot_daily_history(["BTCUSDT"], limit=30, fetch=fetch)
        self.assertEqual(result.accepted_symbols, 0)
        self.assertEqual(result.histories[0].reason_code, "MISSING_OR_IRREGULAR_DAILY_CANDLES")

    def test_rejects_short_or_malformed_symbol_histories_without_silent_acceptance(self):
        def fetch(url):
            if url.endswith("/api/v3/time"):
                return json.dumps({"serverTime": BASE_OPEN_MS + 40 * DAILY_INTERVAL_MILLISECONDS}).encode()
            return json.dumps([kline(index) for index in range(10)]).encode()

        result = fetch_binance_spot_daily_history(["BTCUSDT"], limit=10, fetch=fetch)
        self.assertEqual(result.rejected_symbols, 1)
        self.assertEqual(result.histories[0].reason_code, "INSUFFICIENT_CLOSED_HISTORY")


    def test_fetches_bounded_hourly_candles_with_interval_alignment(self):
        interval_ms = 60 * 60 * 1000
        base = BASE_OPEN_MS - BASE_OPEN_MS % interval_ms
        rows = [kline_interval(index, interval_ms) for index in range(30)]

        def fetch(url):
            if url.endswith("/api/v3/time"):
                return json.dumps({"serverTime": base + 31 * interval_ms}).encode()
            query = parse_qs(urlsplit(url).query)
            self.assertEqual(query["interval"], ["1h"])
            self.assertEqual(query["limit"], ["30"])
            return json.dumps(rows).encode()

        result = fetch_binance_spot_history(["BTCUSDT"], interval="1h", limit=30, fetch=fetch)
        self.assertEqual(result.interval, "1h")
        self.assertEqual(result.accepted_symbols, 1)
        self.assertEqual(result.total_closed_candles, 30)
        self.assertEqual(
            result.histories[0].candles[1].open_time_s - result.histories[0].candles[0].open_time_s,
            3600,
        )

    def test_rejects_unsupported_history_interval(self):
        with self.assertRaisesRegex(ValueError, "interval"):
            fetch_binance_spot_history(["BTCUSDT"], interval="1m", fetch=lambda _: b"{}")

    def test_rejects_duplicate_or_noncanonical_symbol_batches(self):
        with self.assertRaisesRegex(ValueError, "unique"):
            fetch_binance_spot_daily_history(["BTCUSDT", "BTCUSDT"], fetch=lambda _: b"{}")
        with self.assertRaisesRegex(ValueError, "canonical"):
            fetch_binance_spot_daily_history(["btc/usdt"], fetch=lambda _: b"{}")

    def test_rejects_oversized_batch_and_limit(self):
        with self.assertRaisesRegex(ValueError, "symbols must contain"):
            fetch_binance_spot_daily_history(["BTCUSDT"] * 201, fetch=lambda _: b"{}")
        with self.assertRaisesRegex(ValueError, "limit"):
            fetch_binance_spot_daily_history(["BTCUSDT"], limit=1001, fetch=lambda _: b"{}")

    def test_rejects_invalid_kline_close_time(self):
        rows = [kline(index) for index in range(25)]
        rows[4][6] += 1

        def fetch(url):
            if url.endswith("/api/v3/time"):
                return json.dumps({"serverTime": BASE_OPEN_MS + 26 * DAILY_INTERVAL_MILLISECONDS}).encode()
            return json.dumps(rows).encode()

        result = fetch_binance_spot_daily_history(["BTCUSDT"], limit=30, fetch=fetch)
        self.assertEqual(result.rejected_symbols, 1)
        self.assertEqual(result.histories[0].reason_code, "MALFORMED_OR_IRREGULAR_HISTORY")


if __name__ == "__main__":
    unittest.main()
