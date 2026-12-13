import json
import unittest
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit

from markets.research.binance_spot_universe import (
    EXCHANGE_INFO_URL,
    TIME_URL,
    TICKER_24H_PATH,
    BOOK_TICKER_PATH,
    scan_binance_spot_universe,
)


NOW = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)


def market(symbol, base, quote="USDT", spot=True, status="TRADING"):
    return {
        "symbol": symbol, "baseAsset": base, "quoteAsset": quote,
        "status": status, "isSpotTradingAllowed": spot,
    }


def ticker(symbol, volume="2500000", trades=2500, close_time=None):
    close_time = close_time if close_time is not None else int(NOW.timestamp() * 1000)
    return {"symbol": symbol, "quoteVolume": volume, "count": trades, "closeTime": close_time}


def book(symbol, bid="0.999", ask="1.001"):
    return {"symbol": symbol, "bidPrice": bid, "askPrice": ask}


def candle(days_ago):
    open_ms = int((NOW - timedelta(days=days_ago)).timestamp() * 1000)
    return [[open_ms, "1", "1", "1", "1", "1", open_ms + 86_399_999]]


class FakeFetch:
    def __init__(self, *, markets=None, tickers=None, books=None, candles=None):
        self.markets = markets or [market("AAAUSDT", "AAA"), market("BBBUSDT", "BBB")]
        self.tickers = tickers or [ticker("AAAUSDT"), ticker("BBBUSDT", "3000000", 3000)]
        self.books = books or [book("AAAUSDT"), book("BBBUSDT")]
        self.candles = candles or {"AAAUSDT": candle(90), "BBBUSDT": candle(10)}
        self.urls = []

    def __call__(self, url):
        self.urls.append(url)
        if url == EXCHANGE_INFO_URL:
            return json.dumps({"symbols": self.markets}).encode()
        if url == TIME_URL:
            return json.dumps({"serverTime": int(NOW.timestamp() * 1000)}).encode()
        parsed = urlsplit(url)
        if parsed.path.endswith("/ticker/24hr"):
            symbols = json.loads(parse_qs(parsed.query)["symbols"][0])
            return json.dumps([row for row in self.tickers if row["symbol"] in symbols]).encode()
        if parsed.path.endswith("/ticker/bookTicker"):
            symbols = json.loads(parse_qs(parsed.query)["symbols"][0])
            return json.dumps([row for row in self.books if row["symbol"] in symbols]).encode()
        params = parse_qs(parsed.query)
        symbol = params["symbol"][0]
        return json.dumps(self.candles.get(symbol, [])).encode()


class BinanceUniverseScanTests(unittest.TestCase):
    def test_scan_returns_in_memory_screen_results_and_arm_capacity(self):
        fetch = FakeFetch()
        report = scan_binance_spot_universe(fetch=fetch, clock=lambda: NOW, max_listing_probes=10)
        by_symbol = {item.symbol: item for item in report.results}
        self.assertEqual(report.preliminary_candidates, 2)
        self.assertEqual(report.probed, 2)
        self.assertTrue(by_symbol["AAAUSDT"].market_eligible_for_research_screen)
        self.assertIn("INSUFFICIENT_HISTORY_AGE", by_symbol["BBBUSDT"].reason_codes)
        self.assertFalse(by_symbol["AAAUSDT"].research_admitted)
        self.assertFalse(by_symbol["AAAUSDT"].paper_eligible)
        self.assertFalse(by_symbol["AAAUSDT"].execution_authorized)
        self.assertEqual(len(fetch.urls), 6)

    def test_preliminary_filter_rejects_non_spot_inactive_stable_and_thin_pairs(self):
        fetch = FakeFetch(
            markets=[
                market("AAAUSDT", "AAA"),
                market("BBBUSDT", "BBB", spot=False),
                market("CCCUSDT", "CCC", status="HALT"),
                market("USDCUSDT", "USDC"),
                market("DDDUSDT", "DDD"),
                market("BAD/USDT", "BAD"),
            ],
            tickers=[
                ticker("AAAUSDT"),
                ticker("BBBUSDT"),
                ticker("CCCUSDT"),
                ticker("USDCUSDT"),
                ticker("DDDUSDT", volume="100", trades=10),
            ],
            books=[book("AAAUSDT"), book("BBBUSDT"), book("CCCUSDT"), book("USDCUSDT"), book("DDDUSDT")],
            candles={"AAAUSDT": candle(90)},
        )
        report = scan_binance_spot_universe(fetch=fetch, clock=lambda: NOW)
        self.assertEqual(report.preliminary_candidates, 1)
        self.assertEqual(report.probed, 1)
        self.assertEqual(report.noncanonical_symbol_count, 1)

    def test_probe_limit_is_enforced_and_unprobed_count_reported(self):
        fetch = FakeFetch()
        report = scan_binance_spot_universe(fetch=fetch, clock=lambda: NOW, max_listing_probes=1)
        self.assertEqual(report.probed, 1)
        self.assertEqual(report.unprobed, 1)

    def test_rejects_stale_ticker_timestamp(self):
        stale_time = int((NOW - timedelta(minutes=5)).timestamp() * 1000)
        fetch = FakeFetch(tickers=[ticker("AAAUSDT", close_time=stale_time), ticker("BBBUSDT", "3000000", 3000)])
        report = scan_binance_spot_universe(fetch=fetch, clock=lambda: NOW)
        by_symbol = {item.symbol: item for item in report.results}
        self.assertIn("SNAPSHOT_STALE", by_symbol["AAAUSDT"].reason_codes)

    def test_rejects_malformed_exchange_responses(self):
        def bad_fetch(url):
            return b"not-json"
        with self.assertRaises(ValueError):
            scan_binance_spot_universe(fetch=bad_fetch, clock=lambda: NOW)

    def test_probe_limit_validation(self):
        with self.assertRaises(ValueError):
            scan_binance_spot_universe(fetch=FakeFetch(), clock=lambda: NOW, max_listing_probes=201)


if __name__ == "__main__":
    unittest.main()
