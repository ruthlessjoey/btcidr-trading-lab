import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from markets.research.universe_admission import (
    SpotMarketSnapshot,
    UniversePolicy,
    screen_market,
    screen_universe,
)


NOW = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)


def policy(**changes):
    values = dict(
        allowed_venues=("binance",),
        allowed_quote_assets=("USDT", "USDC"),
        excluded_base_assets=("USDT", "USDC", "BUSD", "FDUSD", "DAI"),
        excluded_base_suffixes=("UP", "DOWN", "BULL", "BEAR", "3L", "3S", "5L", "5S"),
        min_quote_volume_24h=Decimal("1000000"),
        min_trade_count_24h=1000,
        max_spread_bps=Decimal("50"),
        min_history_age_seconds=30 * 86400,
        max_snapshot_age_seconds=120,
        max_future_skew_seconds=5,
    )
    values.update(changes)
    return UniversePolicy(**values)


def snapshot(**changes):
    values = dict(
        venue_id="binance",
        symbol="ABCUSDT",
        base_asset="ABC",
        quote_asset="USDT",
        instrument_type="spot",
        trading_status="TRADING",
        spot_trading_allowed=True,
        quote_volume_24h=Decimal("2500000"),
        trade_count_24h=2500,
        bid_price=Decimal("0.999"),
        ask_price=Decimal("1.001"),
        first_available_candle_at_utc=NOW - timedelta(days=90),
        captured_at_utc=NOW - timedelta(seconds=10),
    )
    values.update(changes)
    return SpotMarketSnapshot(**values)


class UniverseAdmissionTests(unittest.TestCase):
    def test_valid_spot_market_passes_screen_only(self):
        result = screen_market(snapshot(), policy(), now_utc=NOW)
        self.assertEqual(result.status, "SCREEN_PASS")
        self.assertTrue(result.market_eligible_for_research_screen)
        self.assertFalse(result.research_admitted)
        self.assertFalse(result.paper_eligible)
        self.assertFalse(result.execution_authorized)
        self.assertAlmostEqual(float(result.spread_bps), 20.0, places=6)

    def test_rejects_unapproved_venue_and_quote(self):
        result = screen_market(snapshot(venue_id="unknown", quote_asset="EUR"), policy(), now_utc=NOW)
        self.assertIn("VENUE_NOT_ALLOWLISTED", result.reason_codes)
        self.assertIn("QUOTE_ASSET_NOT_ALLOWLISTED", result.reason_codes)

    def test_rejects_derivatives_and_non_trading_markets(self):
        for changes, expected in (
            ({"instrument_type": "perpetual"}, "NOT_EXPLICITLY_SPOT_ENABLED"),
            ({"spot_trading_allowed": False}, "NOT_EXPLICITLY_SPOT_ENABLED"),
            ({"trading_status": "HALT"}, "MARKET_NOT_TRADING"),
        ):
            with self.subTest(changes=changes):
                result = screen_market(snapshot(**changes), policy(), now_utc=NOW)
                self.assertIn(expected, result.reason_codes)

    def test_rejects_low_volume_and_trade_count(self):
        result = screen_market(
            snapshot(quote_volume_24h=Decimal("999999"), trade_count_24h=999),
            policy(), now_utc=NOW,
        )
        self.assertIn("INSUFFICIENT_OR_INVALID_QUOTE_VOLUME", result.reason_codes)
        self.assertIn("INSUFFICIENT_OR_INVALID_TRADE_COUNT", result.reason_codes)

    def test_rejects_wide_and_invalid_spreads(self):
        wide = screen_market(snapshot(bid_price=Decimal("0.99"), ask_price=Decimal("1.01")),
                             policy(), now_utc=NOW)
        self.assertIn("SPREAD_ABOVE_LIMIT", wide.reason_codes)
        invalid = screen_market(snapshot(bid_price=Decimal("0"), ask_price=Decimal("1")),
                                policy(), now_utc=NOW)
        self.assertIn("INVALID_BID_ASK", invalid.reason_codes)

    def test_rejects_stale_and_future_capture(self):
        stale = screen_market(snapshot(captured_at_utc=NOW - timedelta(seconds=121)),
                              policy(), now_utc=NOW)
        self.assertIn("SNAPSHOT_STALE", stale.reason_codes)
        future = screen_market(snapshot(captured_at_utc=NOW + timedelta(seconds=6)),
                               policy(), now_utc=NOW)
        self.assertIn("CAPTURE_TIME_IN_FUTURE", future.reason_codes)

    def test_rejects_insufficient_and_future_history(self):
        new = screen_market(snapshot(first_available_candle_at_utc=NOW - timedelta(days=29)),
                            policy(), now_utc=NOW)
        self.assertIn("INSUFFICIENT_HISTORY_AGE", new.reason_codes)
        future = screen_market(snapshot(first_available_candle_at_utc=NOW + timedelta(seconds=1)),
                               policy(), now_utc=NOW)
        self.assertIn("HISTORY_START_IN_FUTURE", future.reason_codes)

    def test_rejects_stablecoin_and_leveraged_base_assets(self):
        stable = screen_market(snapshot(base_asset="USDC"), policy(), now_utc=NOW)
        self.assertIn("BASE_ASSET_EXCLUDED", stable.reason_codes)
        leveraged = screen_market(snapshot(base_asset="ETHUP"), policy(), now_utc=NOW)
        self.assertIn("LEVERAGED_OR_INVERSE_TOKEN_PATTERN", leveraged.reason_codes)

    def test_rejects_noncanonical_asset_case_and_malformed_identifiers(self):
        lowercase = screen_market(snapshot(base_asset="abc"), policy(), now_utc=NOW)
        self.assertIn("INVALID_ASSET_IDENTITY", lowercase.reason_codes)
        malformed = screen_market(snapshot(base_asset=[]), policy(), now_utc=NOW)
        self.assertIn("INVALID_ASSET_IDENTITY", malformed.reason_codes)

    def test_rejects_boolean_and_nonfinite_market_metrics(self):
        for changes in (
            {"quote_volume_24h": True},
            {"bid_price": Decimal("NaN")},
            {"trade_count_24h": True},
        ):
            with self.subTest(changes=changes):
                result = screen_market(snapshot(**changes), policy(), now_utc=NOW)
                self.assertTrue(result.reason_codes)

    def test_naive_timestamps_fail_closed(self):
        result = screen_market(
            snapshot(captured_at_utc=datetime(2026, 12, 13, 11, 59)),
            policy(), now_utc=NOW,
        )
        self.assertIn("CAPTURE_TIME_MISSING_OR_NAIVE", result.reason_codes)

    def test_duplicate_venue_symbol_rejects_every_copy(self):
        results = screen_universe((snapshot(), snapshot()), policy(), now_utc=NOW)
        self.assertEqual(len(results), 2)
        self.assertTrue(all("DUPLICATE_MARKET_IDENTITY" in x.reason_codes for x in results))
        self.assertTrue(all(not x.market_eligible_for_research_screen for x in results))

    def test_universe_output_is_sorted_and_stable(self):
        first = snapshot(symbol="ZZZUSDT", base_asset="ZZZ")
        second = snapshot(symbol="AAAUSDT", base_asset="AAA")
        a = screen_universe((first, second), policy(), now_utc=NOW)
        b = screen_universe((second, first), policy(), now_utc=NOW)
        self.assertEqual(tuple(x.symbol for x in a), ("AAAUSDT", "ZZZUSDT"))
        self.assertEqual(a, b)

    def test_invalid_policy_fails_closed(self):
        with self.assertRaises(ValueError):
            screen_market(snapshot(), policy(allowed_venues=()), now_utc=NOW)


if __name__ == "__main__":
    unittest.main()
