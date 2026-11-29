import unittest

from market_order_availability import (
    MarketOrderAvailabilityError,
    build_market_order_availability_mask,
)


def make_candles(count=4, step=3600):
    return [
        {
            "open_timestamp": index * step,
            "timestamp": (index + 1) * step,
            "open": "100", "high": "101", "low": "99",
            "close": "100", "volume": "1000",
        }
        for index in range(count)
    ]


def interval(start, end, *, trading="Enabled", matching="Enabled",
             market_orders=None, market_type="SPOT", source_ids=None,
             market_symbol="btcusd", pair="BTC/USD",
             status_semantics_version="BITSTAMP_MARKETS_API_V2_PRE_2026_11_09_EXPLICIT",
             legacy_state_evidence=None, semantics_source_ids=None):
    if market_orders is None:
        market_orders = (
            "Enabled"
            if trading == "Enabled" and matching == "Enabled"
            else "Disabled"
        )
    if semantics_source_ids is None:
        semantics_source_ids = ["market-state-semantics"]
    if status_semantics_version == "BITSTAMP_MARKETS_API_V2_PRE_2026_11_09_EXPLICIT" and legacy_state_evidence is None:
        legacy_state_evidence = {
            "trading_source_ids": ["legacy-order-entry"],
            "matching_source_ids": ["legacy-matching"],
            "instant_and_market_orders_source_ids": ["legacy-market-orders"],
        }
    return {
        "market_symbol": market_symbol,
        "pair": pair,
        "start_timestamp": start,
        "end_timestamp": end,
        "market_type": market_type,
        "trading": trading,
        "matching": matching,
        "instant_and_market_orders": market_orders,
        "source_ids": ["official-status-ledger"] if source_ids is None else source_ids,
        "status_semantics_version": status_semantics_version,
        "semantics_source_ids": semantics_source_ids,
        "legacy_state_evidence": legacy_state_evidence,
    }


class MarketOrderAvailabilityTests(unittest.TestCase):
    def test_builds_exact_candle_open_mask_for_enabled_and_halted_intervals(self):
        result = build_market_order_availability_mask(
            make_candles(),
            [
                interval(0, 3600),
                interval(3600, 7200, matching="Disabled"),
                interval(7200, 10800, market_orders="Disabled"),
                interval(10800, 14400),
            ],
                market_symbol="btcusd",
                pair="BTC/USD",
                status_timeline_sha256="a" * 64,
            )
        self.assertEqual(
            result["execution_allowed_at_open"],
            [True, False, False, True],
        )
        self.assertEqual(result["status"], "MARKET_ORDER_AVAILABILITY_MASK_BUILT_V1")
        self.assertEqual(result["market_symbol"], "btcusd")
        self.assertEqual(result["pair"], "BTC/USD")
        self.assertEqual(result["status_timeline_sha256"], "a" * 64)
        self.assertEqual(
            result["source_evidence_authentication"],
            "NOT_PERFORMED_BY_MASK_MODULE",
        )
        self.assertEqual(
            result["status_evidence_source_ids"],
            [
                "legacy-market-orders",
                "legacy-matching",
                "legacy-order-entry",
                "market-state-semantics",
                "official-status-ledger",
            ],
        )
        self.assertEqual(result["blocked_open_timestamps"], [3600, 7200])
        self.assertEqual(result["coverage_start_timestamp"], 0)
        self.assertEqual(result["coverage_end_timestamp"], 14400)

    def test_rejects_status_intervals_from_a_different_market(self):
        with self.assertRaisesRegex(MarketOrderAvailabilityError, "different market identity"):
            build_market_order_availability_mask(
            make_candles(),
                [
                    interval(0, 14400, market_symbol="ethusd", pair="ETH/USD"),
                ],
                market_symbol="btcusd",
                pair="BTC/USD",
                status_timeline_sha256="a" * 64,
            )

    def test_mask_requires_exact_symbol_pair_and_digest(self):
        with self.assertRaisesRegex(MarketOrderAvailabilityError, "identity"):
            build_market_order_availability_mask(
            make_candles(), [interval(0, 14400)],
                market_symbol="ethusd", pair="BTC/USD",
                status_timeline_sha256="a" * 64,
            )
        with self.assertRaisesRegex(MarketOrderAvailabilityError, "SHA-256"):
            build_market_order_availability_mask(
            make_candles(), [interval(0, 14400)],
                market_symbol="btcusd", pair="BTC/USD",
                status_timeline_sha256="not-a-digest",
            )

    def test_legacy_interval_requires_direct_matching_evidence_and_semantics_source(self):
        row = interval(0, 14400)
        row["legacy_state_evidence"]["matching_source_ids"] = []
        with self.assertRaisesRegex(MarketOrderAvailabilityError, "matching_source_ids is invalid"):
            build_market_order_availability_mask(
                make_candles(),
                [row],
                market_symbol="btcusd", pair="BTC/USD",
                status_timeline_sha256="a" * 64,
            )
        row = interval(0, 14400, semantics_source_ids=[])
        with self.assertRaisesRegex(MarketOrderAvailabilityError, "semantics source IDs are invalid"):
            build_market_order_availability_mask(
                make_candles(),
                [row],
                market_symbol="btcusd", pair="BTC/USD",
                status_timeline_sha256="a" * 64,
            )

    def test_mask_rejects_legacy_timeline_intersecting_semantics_change_date(self):
        row = interval(0, 1794182401)
        with self.assertRaisesRegex(MarketOrderAvailabilityError, "ambiguous 2026-11-09"):
            build_market_order_availability_mask(
                make_candles(),
                [row],
                market_symbol="btcusd", pair="BTC/USD",
                status_timeline_sha256="a" * 64,
            )

    def test_mask_rejects_current_semantics_before_november_10_utc(self):
        row = interval(
            0, 14400,
            status_semantics_version="BITSTAMP_MARKETS_API_V2_POST_2026_11_09",
        )
        with self.assertRaisesRegex(MarketOrderAvailabilityError, "cannot be used before"):
            build_market_order_availability_mask(
                make_candles(),
                [row],
                market_symbol="btcusd", pair="BTC/USD",
                status_timeline_sha256="a" * 64,
            )

    def test_current_semantics_mask_does_not_require_legacy_reconstruction_evidence(self):
        row = interval(
            1794268800, 1794268800 + 4 * 3600,
            status_semantics_version="BITSTAMP_MARKETS_API_V2_POST_2026_11_09",
            legacy_state_evidence=None,
        )
        candles = [
            {
                "open_timestamp": 1794268800 + i * 3600,
                "timestamp": 1794268800 + (i + 1) * 3600,
                "open": "100", "high": "101", "low": "99",
                "close": "100", "volume": "1000",
            }
            for i in range(4)
        ]
        result = build_market_order_availability_mask(
            candles, [row],
            market_symbol="btcusd", pair="BTC/USD",
            status_timeline_sha256="a" * 64,
        )
        self.assertEqual(result["status_semantics_versions"], [
            "BITSTAMP_MARKETS_API_V2_POST_2026_11_09"
        ])
        self.assertEqual(result["execution_allowed_at_open"], [True] * 4)

    def test_mask_rejects_unknown_status_semantics_version(self):
        row = interval(0, 14400, status_semantics_version="LEGACY_GUESS")
        with self.assertRaisesRegex(MarketOrderAvailabilityError, "unknown status semantics"):
            build_market_order_availability_mask(
                make_candles(),
                [row],
                market_symbol="btcusd", pair="BTC/USD",
                status_timeline_sha256="a" * 64,
            )

    def test_post_only_interval_is_not_market_order_executable(self):
        result = build_market_order_availability_mask(
            make_candles(3),
            [
                interval(0, 3600),
                interval(3600, 7200, market_orders="Disabled"),
                interval(7200, 10800),
            ],
                market_symbol="btcusd",
                pair="BTC/USD",
                status_timeline_sha256="a" * 64,
            )
        self.assertEqual(result["execution_allowed_at_open"], [True, False, True])

    def test_accepts_timeline_that_starts_before_and_ends_after_the_candle_slice(self):
        rows = make_candles(2)
        rows[0]["open_timestamp"] = 3600
        rows[0]["timestamp"] = 7200
        rows[1]["open_timestamp"] = 7200
        rows[1]["timestamp"] = 10800
        result = build_market_order_availability_mask(
            rows,
            [
                interval(0, 3600, matching="Disabled"),
                interval(3600, 7200),
                interval(7200, 10800, matching="Disabled"),
                interval(10800, 14400),
            ],
                market_symbol="btcusd",
                pair="BTC/USD",
                status_timeline_sha256="a" * 64,
            )
        self.assertEqual(result["execution_allowed_at_open"], [True, False])
        self.assertEqual(result["coverage_start_timestamp"], 3600)
        self.assertEqual(result["coverage_end_timestamp"], 10800)

    def test_rejects_timeline_whose_first_interval_starts_after_the_candle_slice(self):
        with self.assertRaisesRegex(MarketOrderAvailabilityError, "starts after the first candle"):
            build_market_order_availability_mask(
            make_candles(2),
                [interval(3600, 7200), interval(7200, 10800)],
                market_symbol="btcusd",
                pair="BTC/USD",
                status_timeline_sha256="a" * 64,
            )

    def test_status_timeline_must_cover_entire_window_without_gaps(self):
        with self.assertRaisesRegex(MarketOrderAvailabilityError, "gap, overlap"):
            build_market_order_availability_mask(
            make_candles(),
                [interval(0, 3600), interval(7200, 14400)],
                market_symbol="btcusd",
                pair="BTC/USD",
                status_timeline_sha256="a" * 64,
            )
        with self.assertRaisesRegex(MarketOrderAvailabilityError, "does not cover"):
            build_market_order_availability_mask(
            make_candles(),
                [interval(0, 3600), interval(3600, 10800)],
                market_symbol="btcusd",
                pair="BTC/USD",
                status_timeline_sha256="a" * 64,
            )

    def test_accepts_a_complete_timeline_that_extends_beyond_a_candle_slice(self):
        result = build_market_order_availability_mask(
            make_candles(2),
            [
                interval(0, 3600),
                interval(3600, 7200, matching="Disabled"),
                interval(7200, 14400),
            ],
                market_symbol="btcusd",
                pair="BTC/USD",
                status_timeline_sha256="a" * 64,
            )
        self.assertEqual(result["execution_allowed_at_open"], [True, False])
        self.assertEqual(result["coverage_end_timestamp"], 7200)

    def test_overlapping_intervals_are_rejected(self):
        with self.assertRaisesRegex(MarketOrderAvailabilityError, "gap, overlap"):
            build_market_order_availability_mask(
            make_candles(),
                [interval(0, 7200), interval(3600, 14400)],
                market_symbol="btcusd",
                pair="BTC/USD",
                status_timeline_sha256="a" * 64,
            )

    def test_unknown_status_cannot_be_promoted_to_enabled(self):
        row = interval(0, 14400)
        row["matching"] = "Unknown"
        with self.assertRaisesRegex(MarketOrderAvailabilityError, "unknown matching"):
            build_market_order_availability_mask(make_candles(), [row],
            market_symbol="btcusd",
            pair="BTC/USD",
            status_timeline_sha256="a" * 64,
        )

    def test_non_spot_or_missing_source_references_fail_closed(self):
        row = interval(0, 14400, market_type="FUTURES")
        with self.assertRaisesRegex(MarketOrderAvailabilityError, "only SPOT"):
            build_market_order_availability_mask(make_candles(), [row],
            market_symbol="btcusd",
            pair="BTC/USD",
            status_timeline_sha256="a" * 64,
        )
        row = interval(0, 14400, source_ids=[])
        with self.assertRaisesRegex(MarketOrderAvailabilityError, "source evidence IDs"):
            build_market_order_availability_mask(make_candles(), [row],
            market_symbol="btcusd",
            pair="BTC/USD",
            status_timeline_sha256="a" * 64,
        )

    def test_contradictory_market_order_state_is_rejected(self):
        row = interval(0, 14400, matching="Disabled", market_orders="Enabled")
        with self.assertRaisesRegex(MarketOrderAvailabilityError, "enables market orders while"):
            build_market_order_availability_mask(make_candles(), [row],
            market_symbol="btcusd",
            pair="BTC/USD",
            status_timeline_sha256="a" * 64,
        )
        row = interval(0, 14400, trading="Disabled", market_orders="Enabled")
        with self.assertRaisesRegex(MarketOrderAvailabilityError, "enables market orders while"):
            build_market_order_availability_mask(make_candles(), [row],
            market_symbol="btcusd",
            pair="BTC/USD",
            status_timeline_sha256="a" * 64,
        )

    def test_timestamp_and_source_id_fields_are_bounded(self):
        rows = make_candles(2)
        rows[0]["open_timestamp"] = 253402300800
        with self.assertRaisesRegex(MarketOrderAvailabilityError, "supported Unix timestamp"):
            build_market_order_availability_mask(rows, [interval(0, 7200)],
            market_symbol="btcusd",
            pair="BTC/USD",
            status_timeline_sha256="a" * 64,
        )
        row = interval(0, 7200, source_ids=["x" * 129])
        with self.assertRaisesRegex(MarketOrderAvailabilityError, "source evidence IDs"):
            build_market_order_availability_mask(make_candles(2), [row],
            market_symbol="btcusd",
            pair="BTC/USD",
            status_timeline_sha256="a" * 64,
        )
        row = interval(0, 7200, source_ids=["id"] * 33)
        with self.assertRaisesRegex(MarketOrderAvailabilityError, "source evidence IDs"):
            build_market_order_availability_mask(make_candles(2), [row],
            market_symbol="btcusd",
            pair="BTC/USD",
            status_timeline_sha256="a" * 64,
        )

    def test_state_values_must_be_strings(self):
        row = interval(0, 14400)
        row["matching"] = ["Enabled"]
        with self.assertRaisesRegex(MarketOrderAvailabilityError, "unknown matching"):
            build_market_order_availability_mask(make_candles(), [row],
            market_symbol="btcusd",
            pair="BTC/USD",
            status_timeline_sha256="a" * 64,
        )

    def test_trading_disabled_is_non_executable(self):
        result = build_market_order_availability_mask(
            make_candles(2),
            [
                interval(0, 3600, trading="Disabled"),
                interval(3600, 7200),
            ],
                market_symbol="btcusd",
                pair="BTC/USD",
                status_timeline_sha256="a" * 64,
            )
        self.assertEqual(result["execution_allowed_at_open"], [False, True])

    def test_candle_schedule_gaps_and_invalid_timestamps_are_rejected(self):
        rows = make_candles()
        rows[2]["open_timestamp"] += 1
        with self.assertRaisesRegex(MarketOrderAvailabilityError, "not aligned"):
            build_market_order_availability_mask(rows, [interval(0, 14401)],
            market_symbol="btcusd",
            pair="BTC/USD",
            status_timeline_sha256="a" * 64,
        )
        rows = make_candles()
        rows[0]["open_timestamp"] = True
        with self.assertRaisesRegex(MarketOrderAvailabilityError, "supported Unix timestamp"):
            build_market_order_availability_mask(rows, [interval(0, 14400)],
            market_symbol="btcusd",
            pair="BTC/USD",
            status_timeline_sha256="a" * 64,
        )


if __name__ == "__main__":
    unittest.main()
