import unittest

from markets.providers.transport import (
    TransportFailure,
    live_binance_market_data_transport,
    validate_binance_market_data_url,
)


class FakeResponse:
    def __init__(self, body, url="https://data-api.binance.vision/api/v3/time", status=200):
        self.body = body
        self.url = url
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def geturl(self):
        return self.url

    def read(self, size=-1):
        return self.body[:size]


class BinanceMarketTransportTests(unittest.TestCase):
    def test_accepts_only_approved_public_get_urls(self):
        valid = (
            "https://data-api.binance.vision/api/v3/exchangeInfo?permissions=SPOT&showPermissionSets=false&symbolStatus=TRADING",
            "https://data-api.binance.vision/api/v3/time",
            "https://data-api.binance.vision/api/v3/ticker/24hr?symbols=%5B%22BTCUSDT%22%2C%22ETHUSDT%22%5D",
            "https://data-api.binance.vision/api/v3/ticker/bookTicker?symbols=%5B%22BTCUSDT%22%2C%22ETHUSDT%22%5D",
            "https://data-api.binance.vision/api/v3/klines?symbol=BTCUSDT&interval=1d&startTime=0&limit=1",
            "https://data-api.binance.vision/api/v3/klines?symbol=BTCUSDT&interval=1d&limit=500",
            "https://data-api.binance.vision/api/v3/klines?symbol=ETH-USDT&interval=1d&limit=1000",
            "https://data-api.binance.vision/api/v3/ticker/24hr?symbols=%5B%22BTCUSDT%22%5D",
            "https://data-api.binance.vision/api/v3/ticker/24hr?symbols=%5B%22BTCUSDT_202612%22%2C%22ETH-USDT%22%5D",
        )
        for url in valid:
            with self.subTest(url=url):
                self.assertEqual(validate_binance_market_data_url(url), url)

    def test_rejects_wrong_host_scheme_path_and_unbounded_queries(self):
        invalid = (
            "http://data-api.binance.vision/api/v3/time",
            "https://api.binance.com/api/v3/exchangeInfo",
            "https://data-api.binance.vision.evil.test/api/v3/exchangeInfo",
            "https://www.tokocrypto.com/api/v3/klines",
            "https://www.tokocrypto.site/api/v3/klines",
            "https://data-api.binance.vision/api/v3/account",
            "https://data-api.binance.vision/api/v3/time?symbol=BTCUSDT",
            "https://data-api.binance.vision/api/v3/ticker/24hr",
            "https://data-api.binance.vision/api/v3/ticker/bookTicker?symbols=%5B%22BTCUSDT%22%2C%22BTCUSDT%22%5D",
            "https://data-api.binance.vision/api/v3/klines?symbol=BTCUSDT&interval=1m&startTime=0&limit=1000",
            "https://data-api.binance.vision/api/v3/klines?symbol=BTCUSDT&interval=1d&limit=1001",
            "https://data-api.binance.vision/api/v3/klines?symbol=BTCUSDT&interval=1d&limit=0",
            "https://data-api.binance.vision/api/v3/klines?symbol=BTCUSDT&interval=1d&limit=500&startTime=-1",
            "https://data-api.binance.vision/api/v3/klines?symbol=BTCUSDT&interval=1d&limit=500&startTime=100&endTime=50",
        )
        for url in invalid:
            with self.subTest(url=url), self.assertRaises(ValueError):
                validate_binance_market_data_url(url)

    def test_rejects_duplicate_query_parameters_and_credentials(self):
        with self.assertRaises(ValueError):
            validate_binance_market_data_url(
                "https://data-api.binance.vision/api/v3/klines?symbol=BTCUSDT&symbol=ETHUSDT&interval=1d&startTime=0&limit=1"
            )
        with self.assertRaises(ValueError):
            validate_binance_market_data_url(
                "https://user@data-api.binance.vision/api/v3/exchangeInfo"
            )

    def test_performs_bounded_get_and_returns_bytes(self):
        seen = {}

        def opener(request, timeout):
            seen["method"] = request.get_method()
            seen["timeout"] = timeout
            return FakeResponse(b'{"ok":true}', url=request.full_url)

        body = live_binance_market_data_transport(
            "https://data-api.binance.vision/api/v3/ticker/24hr?symbols=%5B%22BTCUSDT%22%5D",
            opener=opener,
            max_bytes=100,
        )
        self.assertEqual(body, b'{"ok":true}')
        self.assertEqual(seen["method"], "GET")
        self.assertGreater(seen["timeout"], 0)

    def test_rejects_oversized_response_and_redirect_target(self):
        def too_large(request, timeout):
            return FakeResponse(b"x" * 11, url=request.full_url)

        with self.assertRaises(TransportFailure):
            live_binance_market_data_transport(
                "https://data-api.binance.vision/api/v3/ticker/24hr?symbols=%5B%22BTCUSDT%22%5D",
                opener=too_large,
                max_bytes=10,
            )

        def redirected(request, timeout):
            return FakeResponse(b"{}", url="https://evil.example/api/v3/ticker/24hr")

        with self.assertRaises(ValueError):
            live_binance_market_data_transport(
                "https://data-api.binance.vision/api/v3/ticker/24hr?symbols=%5B%22BTCUSDT%22%5D",
                opener=redirected,
            )


if __name__ == "__main__":
    unittest.main()
