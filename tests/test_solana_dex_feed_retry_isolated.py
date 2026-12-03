"""Isolated regression tests for bounded DEX Screener 429 retries.

Imports only markets.providers.solana_dex_feed and standard-library modules.
No runner, risk, validator, report, or trading execution modules are imported.
"""
import json
from email.message import Message
from urllib.error import HTTPError
from unittest.mock import patch

from markets.providers.solana_dex_feed import SolanaDexFeed, SolanaDexFeedError


class Response:
    def __init__(self, url):
        self.url = url

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def geturl(self):
        return self.url

    def read(self, size):
        return json.dumps({"pairs": []}).encode()


class FlakyOpener:
    def __init__(self, failures, url):
        self.failures = failures
        self.url = url
        self.calls = 0

    def open(self, request, timeout):
        self.calls += 1
        if self.calls <= self.failures:
            headers = Message()
            headers["Retry-After"] = "0"
            raise HTTPError(self.url, 429, "rate limited", headers, None)
        return Response(self.url)


def test_dexscreener_429_retries_are_bounded_and_recover():
    url = "https://api.dexscreener.com/latest/dex/pairs/solana/Pool111"
    feed = SolanaDexFeed()
    opener = FlakyOpener(failures=2, url=url)
    feed._opener = opener

    with patch("markets.providers.solana_dex_feed.time.sleep") as sleep:
        payload = feed._get_json(url)

    assert payload == {"pairs": []}
    assert opener.calls == 3
    assert sleep.call_count == 2
    assert all(call.args[0] >= 2.0 for call in sleep.call_args_list)


def test_dexscreener_persistent_429_fails_closed_after_retry_budget():
    url = "https://api.dexscreener.com/latest/dex/pairs/solana/Pool111"
    feed = SolanaDexFeed()
    opener = FlakyOpener(failures=99, url=url)
    feed._opener = opener

    with patch("markets.providers.solana_dex_feed.time.sleep"):
        try:
            feed._get_json(url)
        except SolanaDexFeedError as exc:
            assert "HTTP 429" in str(exc)
        else:
            raise AssertionError("persistent HTTP 429 must fail closed")

    assert opener.calls == 3
