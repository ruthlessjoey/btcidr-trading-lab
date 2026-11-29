import io
import json
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch
from decimal import Decimal, getcontext

from research_runner import (
    backtest,
    evaluate_market,
    make_signals,
    _signals_for_segment,
    split_ranges,
    plan_walk_forward_folds,
    _backtest_walk_forward_fold,
    _cost_sensitivity_matrix,
    COST_SENSITIVITY_MULTIPLIERS,
    PARTICIPATION_SENSITIVITY_LEVELS,
    _market_impact_sensitivity_matrix,
    MARKET_IMPACT_SURCHARGE_BPS,
    assess_global_oos_calendar_alignment,
    validate_preregistered_run,
    _epoch,
    main,
)
from market_order_availability import build_market_order_availability_mask


def structured_availability_mask(candles, *, availability=None, source_ids=None):
    availability = [True] * len(candles) if availability is None else availability
    return {
        "status": "MARKET_ORDER_AVAILABILITY_MASK_BUILT_V1",
        "source_evidence_authentication": "NOT_PERFORMED_BY_MASK_MODULE",
        "market_symbol": "btcusd",
        "pair": "BTC/USD",
        "status_timeline_sha256": "c" * 64,
        "status_semantics_versions": ["BITSTAMP_MARKETS_API_V2_PRE_2026_11_09_EXPLICIT"],
        "status_evidence_source_ids": ["official-status-ledger"] if source_ids is None else source_ids,
        "candle_count": len(candles),
        "status_interval_count": 1,
        "coverage_start_timestamp": candles[0]["open_timestamp"],
        "coverage_end_timestamp": candles[-1]["timestamp"],
        "execution_allowed_at_open": availability,
        "blocked_open_timestamps": [
            row["open_timestamp"] for row, allowed in zip(candles, availability)
            if not allowed
        ],
    }


def candle(open_price="100", close_price="100", volume="10000", low_price=None):
    low = min(Decimal(open_price), Decimal(close_price)) if low_price is None else Decimal(low_price)
    return {
        "open": open_price,
        "high": str(max(Decimal(open_price), Decimal(close_price))),
        "low": str(low),
        "close": close_price,
        "volume": volume,
    }


class ResearchRunnerTests(unittest.TestCase):
    def test_global_oos_calendar_maps_per_market_inception_to_identical_utc_windows(self):
        start = 1704067200
        candles = [{
            "open_timestamp": start + index * 3600,
            "timestamp": start + (index + 1) * 3600,
            "open": "100", "high": "100", "low": "100",
            "close": "100", "volume": "10000",
        } for index in range(6200)]
        later_market_candles = candles[100:]
        aligned = assess_global_oos_calendar_alignment([
            ({"market_symbol": "btcusd"}, {"candles": candles}),
            ({"market_symbol": "pepeusd"}, {"candles": later_market_candles}),
        ])
        self.assertTrue(aligned["aligned"])
        self.assertEqual(
            aligned["status"], "ALIGNED_PER_MARKET_INCEPTION_COMMON_UTC_OOS_V1"
        )
        self.assertEqual(aligned["common_start_timestamp"], start + 100 * 3600)
        self.assertEqual(
            aligned["market_calendars"]["btcusd"],
            aligned["market_calendars"]["pepeusd"],
        )
        self.assertGreater(
            aligned["fold_plans_by_market"]["btcusd"][0]["test_start"],
            aligned["fold_plans_by_market"]["pepeusd"][0]["test_start"],
        )
        self.assertEqual(
            aligned["holdouts_by_market"]["btcusd"]["start_timestamp"],
            aligned["holdouts_by_market"]["pepeusd"]["start_timestamp"],
        )

        shifted = [{
            **row,
            "open_timestamp": row["open_timestamp"] + 24 * 3600,
            "timestamp": row["timestamp"] + 24 * 3600,
        } for row in candles]
        mismatch = assess_global_oos_calendar_alignment([
            ({"market_symbol": "btcusd"}, {"candles": candles}),
            ({"market_symbol": "pepeusd"}, {"candles": shifted}),
        ])
        self.assertFalse(mismatch["aligned"])
        self.assertEqual(mismatch["status"], "BLOCKED_GLOBAL_OOS_CALENDAR_MISMATCH")
        self.assertIn("common end boundary", mismatch["reason"])

    def test_global_oos_calendar_blocks_missing_or_noncontiguous_timestamps(self):
        candles = [{
            "open_timestamp": 1704067200 + index * 3600,
            "timestamp": 1704067200 + (index + 1) * 3600,
        } for index in range(6000)]
        missing = assess_global_oos_calendar_alignment([
            ({"market_symbol": "btc"}, {"candles": []}),
        ])
        self.assertFalse(missing["aligned"])
        invalid = [dict(row) for row in candles]
        target_index = plan_walk_forward_folds(len(candles))[0]["test_end"] - 1
        invalid[target_index].pop("timestamp")
        result = assess_global_oos_calendar_alignment([
            ({"market_symbol": "btc"}, {"candles": invalid}),
        ])
        self.assertFalse(result["aligned"])
        self.assertEqual(result["status"], "BLOCKED_GLOBAL_OOS_CALENDAR_INVALID")

    def test_evaluate_market_uses_mapped_global_fold_and_holdout_indices(self):
        start = 1704067200
        all_candles = [{
            "open_timestamp": start + index * 3600,
            "timestamp": start + (index + 1) * 3600,
            "open": "100", "high": "101", "low": "99",
            "close": "100", "volume": "10000",
        } for index in range(6200)]
        later_candles = all_candles[100:]
        alignment = assess_global_oos_calendar_alignment([
            ({"market_symbol": "btcusd"}, {"candles": all_candles}),
            ({"market_symbol": "pepeusd"}, {"candles": later_candles}),
        ])
        plan = alignment["fold_plans_by_market"]["pepeusd"]
        holdout = alignment["holdouts_by_market"]["pepeusd"]
        dataset = {
            "market_symbol": "pepeusd", "pair": "PEPE/USD",
            "row_count": len(later_candles),
            "first_open_timestamp": later_candles[0]["open_timestamp"],
            "last_close_timestamp": later_candles[-1]["timestamp"],
            "dataset_sha256": "a" * 64,
            "raw_page_sha256": "b" * 64, "page_count": 1,
            "coverage_status": "CONTIGUOUS", "gap_count": 0,
            "candles": later_candles,
        }
        result = evaluate_market(
            {"market_symbol": "pepeusd"}, dataset,
            registered_trial_count=2, bootstrap_replicates=1000,
            compute_promotion=False, fold_plan=plan, final_holdout=holdout,
        )
        self.assertEqual(result["walk_forward_folds"][0]["test_start"], plan[0]["test_start"])
        self.assertEqual(result["walk_forward_folds"][-1]["test_end"], plan[-1]["test_end"])
        self.assertEqual(result["final_holdout"]["start_index"], holdout["start_index"])
        self.assertEqual(
            result["final_holdout"]["start_timestamp"],
            alignment["market_calendars"]["btcusd"][-1]["oos_end_timestamp_exclusive"]
            + (holdout["start_index"] - plan[-1]["test_end"]) * 3600,
        )

    def test_point_in_time_gate_blocks_before_any_public_request(self):
        output = io.StringIO()
        with patch(
            "research_runner.fetch_spot_markets",
            side_effect=AssertionError("market metadata request must not occur"),
        ) as markets_request, patch(
            "research_runner.fetch_spot_history",
            side_effect=AssertionError("OHLC request must not occur"),
        ) as history_request, redirect_stdout(output):
            result = main([
                "--start", "2024-01-01",
                "--end", "2026-11-01",
                "--symbols", "btcusd,ethusd,xrpusd,dogeusd,shibusd,pepeusd,solusd",
                "--min-markets", "3",
                "--require-meme",
            ])
        self.assertEqual(result, 2)
        payload = json.loads(output.getvalue())
        self.assertEqual(payload["status"], "BLOCKED")
        self.assertIn("point-in-time", payload["error"])
        self.assertIn("digest is not pinned", payload["error"])
        markets_request.assert_not_called()
        history_request.assert_not_called()

    def test_sma_signals_are_causal_and_long_only(self):
        closes_a = [str(100 + index) for index in range(60)]
        closes_b = closes_a[:51] + [str(1000 - index) for index in range(51, 60)]
        candles_a = [{"close": value} for value in closes_a]
        candles_b = [{"close": value} for value in closes_b]

        signals_a = make_signals("SMA20_50_LONG_ONLY", candles_a)
        signals_b = make_signals("SMA20_50_LONG_ONLY", candles_b)

        self.assertEqual(signals_a[:51], signals_b[:51])
        self.assertEqual(signals_a[49], 1)
        self.assertTrue(set(signals_a).issubset({0, 1}))

    def test_sma_threshold_uses_fixed_precision_independent_of_global_context(self):
        previous_precision = getcontext().prec
        try:
            getcontext().prec = 8
            closes = ["100"] * 49 + ["100.000000000000000000000000000000000001"]
            candles = [{"close": value} for value in closes]
            signals = make_signals("SMA20_50_LONG_ONLY", candles)
            self.assertEqual(signals[-1], 1)
            self.assertEqual(getcontext().prec, 8)
        finally:
            getcontext().prec = previous_precision

    def test_backtest_uses_and_restores_fixed_decimal_context(self):
        previous_precision = getcontext().prec
        try:
            getcontext().prec = 7
            result = backtest(
                [candle(), candle("100", "101")],
                [1, 0],
                fee_bps=Decimal("16"),
                half_spread_bps=Decimal("5"),
                slippage_bps=Decimal("10"),
            )
            self.assertTrue(result["final_equity"])
            self.assertEqual(getcontext().prec, 7)
        finally:
            getcontext().prec = previous_precision

    def test_rsi_strategy_enters_after_decline_and_exits_after_reversal(self):
        closes = [str(100 - index) for index in range(20)]
        closes.extend(str(value) for value in (120, 130, 140, 150, 160, 170))
        candles = [{"close": value} for value in closes]

        signals = make_signals("RSI14_MEAN_REVERSION_LONG_ONLY", candles)

        self.assertEqual(signals[14], 1)
        self.assertEqual(signals[-1], 0)
        self.assertTrue(set(signals).issubset({0, 1}))

    def test_rsi_flat_window_is_neutral_and_does_not_force_exit(self):
        closes = [str(100 - index) for index in range(15)]
        closes.extend(["86"] * 14)
        candles = [{"close": value} for value in closes]

        signals = make_signals("RSI14_MEAN_REVERSION_LONG_ONLY", candles)

        self.assertEqual(signals[14], 1)
        # The latest 14 changes are all zero: RSI must be 50, so the
        # existing long target is maintained rather than falsely exited.
        self.assertEqual(signals[28], 1)
        self.assertTrue(set(signals).issubset({0, 1}))

    def test_backtest_executes_at_next_open_and_accounts_for_costs(self):
        candles = [
            candle("100", "100"),
            candle("100", "105"),
            candle("110", "110"),
            candle("110", "110"),
        ]
        signals = [1, 0, 0, 0]

        result = backtest(
            candles, signals,
            fee_bps=Decimal("16"),
            half_spread_bps=Decimal("5"),
            slippage_bps=Decimal("10"),
        )
        free_cost_result = backtest(
            candles, signals,
            fee_bps=Decimal("0"),
            half_spread_bps=Decimal("0"),
            slippage_bps=Decimal("0"),
        )

        self.assertEqual(result["fill_count"], 2)
        self.assertEqual(result["closed_cycles"], 1)
        self.assertEqual(result["sample_status"], "INSUFFICIENT_CLOSED_CYCLES")
        self.assertGreater(Decimal(result["fees_paid"]), Decimal("0"))
        self.assertGreater(Decimal(result["final_equity"]), Decimal("10000"))
        self.assertLess(
            Decimal(result["final_equity"]),
            Decimal(free_cost_result["final_equity"]),
        )

    def test_backtest_holds_position_through_halt_then_exits_when_available(self):
        candles = [
            candle("100", "100"),
            candle("100", "100"),
            candle("80", "80"),
            candle("75", "75"),
            candle("90", "90"),
        ]
        signals = [1, 0, 0, 0, 0]
        availability = [True, True, False, False, True]
        result = backtest(
            candles, signals,
            fee_bps=Decimal("0"),
            half_spread_bps=Decimal("0"),
            slippage_bps=Decimal("0"),
            execution_allowed_at_open=availability,
        )
        self.assertEqual(result["fill_count"], 2)
        self.assertEqual(result["closed_cycles"], 1)
        self.assertEqual(result["terminal_position_status"], "FLAT")
        self.assertEqual(result["final_equity"], "9000.00")

    def test_backtest_rejects_malformed_market_order_availability_mask(self):
        candles = [candle(), candle()]
        costs = {
            "fee_bps": Decimal("0"),
            "half_spread_bps": Decimal("0"),
            "slippage_bps": Decimal("0"),
        }
        with self.assertRaisesRegex(ValueError, "match the candle count"):
            backtest(candles, [0, 1], execution_allowed_at_open=[True], **costs)
        with self.assertRaisesRegex(ValueError, "exact booleans"):
            backtest(candles, [0, 1], execution_allowed_at_open=[True, 1], **costs)

    def test_intrabar_low_drawdown_is_not_hidden_by_candle_close(self):
        candles = [
            candle("100", "100"),
            candle("100", "105", low_price="70"),
            candle("110", "110"),
            candle("110", "110"),
        ]
        result = backtest(
            candles, [1, 0, 0, 0],
            fee_bps=Decimal("16"),
            half_spread_bps=Decimal("5"),
            slippage_bps=Decimal("10"),
        )
        self.assertGreater(Decimal(result["max_drawdown_intrabar_pct"]), Decimal("20"))
        self.assertLess(
            Decimal(result["max_drawdown_close_pct"]),
            Decimal(result["max_drawdown_intrabar_pct"]),
        )
        self.assertEqual(
            result["max_drawdown_pct"],
            result["max_drawdown_intrabar_pct"],
        )

    def test_intrabar_drawdown_includes_high_first_peak_before_low(self):
        # The high-to-low path is the worst ordering allowed by OHLC for a
        # long-only position. Omitting the high would understate peak-to-trough risk.
        candles = [
            candle("100", "100"),
            {**candle("100", "110", low_price="70"), "high": "150"},
            candle("110", "110"),
        ]
        result = backtest(
            candles, [1, 1, 0],
            fee_bps=Decimal("16"),
            half_spread_bps=Decimal("5"),
            slippage_bps=Decimal("10"),
        )
        self.assertGreater(
            Decimal(result["max_drawdown_intrabar_pct"]),
            Decimal("50"),
        )
        self.assertLess(
            Decimal(result["max_drawdown_close_pct"]),
            Decimal(result["max_drawdown_intrabar_pct"]),
        )
        self.assertEqual(
            result["max_drawdown_pct"],
            result["max_drawdown_intrabar_pct"],
        )
        self.assertEqual(
            result["drawdown_path_assumption"],
            "WORST_CASE_HIGH_BEFORE_LOW",
        )

    def test_open_terminal_position_has_mark_to_market_but_no_realized_net_return(self):
        result = backtest(
            [candle("100", "100"), candle("100", "105"), candle("110", "112")],
            [1, 1, 1],
            fee_bps=Decimal("16"),
            half_spread_bps=Decimal("5"),
            slippage_bps=Decimal("10"),
        )
        self.assertGreater(Decimal(result["open_position_at_end"]), Decimal("0"))
        self.assertIsNone(result["net_return_pct"])
        self.assertIsNotNone(result["mark_to_market_return_pct"])
        self.assertEqual(
            result["return_valuation"],
            "MARK_TO_MARKET_AFTER_EXECUTED_COSTS",
        )
        self.assertEqual(
            result["terminal_position_status"],
            "OPEN_MARKED_TO_MARKET_NO_EXIT_FILL",
        )
        self.assertGreater(Decimal(result["open_position_mark_value"]), Decimal("0"))

    def test_flat_terminal_position_reports_realized_net_return(self):
        result = backtest(
            [candle("100", "100"), candle("100", "105"), candle("110", "110")],
            [1, 0, 0],
            fee_bps=Decimal("16"),
            half_spread_bps=Decimal("5"),
            slippage_bps=Decimal("10"),
        )
        self.assertEqual(Decimal(result["open_position_at_end"]), Decimal("0"))
        self.assertIsNotNone(result["net_return_pct"])
        self.assertEqual(
            result["net_return_pct"],
            result["mark_to_market_return_pct"],
        )
        self.assertEqual(result["terminal_position_status"], "FLAT")
        self.assertEqual(result["return_valuation"], "REALIZED_NET_AFTER_COSTS_TERMINAL_FLAT")
        self.assertEqual(Decimal(result["open_position_mark_value"]), Decimal("0"))

    def test_backtest_rejects_invalid_candle_low(self):
        candles = [candle(), candle("100", "105", low_price="101")]
        with self.assertRaisesRegex(ValueError, "candle low"):
            backtest(
                candles, [1, 0],
                fee_bps=Decimal("16"),
                half_spread_bps=Decimal("5"),
                slippage_bps=Decimal("10"),
            )

    def test_zero_prior_volume_prevents_entry(self):
        candles = [candle(volume="0"), candle("100", "101", volume="10000")]
        result = backtest(
            candles, [1, 1],
            fee_bps=Decimal("16"),
            half_spread_bps=Decimal("5"),
            slippage_bps=Decimal("10"),
        )
        self.assertEqual(result["fill_count"], 0)
        self.assertEqual(result["open_position_at_end"], "0E-12")

    def test_preregistered_date_boundaries_map_to_exact_utc_midnight(self):
        # The final requested candle must close exactly at 2026-11-01 00:00 UTC.
        self.assertEqual(_epoch("2024-01-01"), 1704067200)
        self.assertEqual(_epoch("2026-11-01"), 1793491200)

    def test_date_boundary_rejects_non_iso_date(self):
        with self.assertRaisesRegex(ValueError, "YYYY-MM-DD"):
            _epoch("2026/11/01")

    def test_runner_accepts_only_the_frozen_preregistered_configuration(self):
        symbols = "btcusd,ethusd,xrpusd,dogeusd,shibusd,pepeusd,solusd"
        self.assertEqual(
            validate_preregistered_run("2024-01-01", "2026-11-01", symbols, 3, True),
            ["btcusd", "ethusd", "xrpusd", "dogeusd", "shibusd", "pepeusd", "solusd"],
        )

    def test_runner_rejects_date_range_override(self):
        with self.assertRaisesRegex(ValueError, "date range differs"):
            validate_preregistered_run(
                "2024-01-01", "2026-10-01",
                "btcusd,ethusd,xrpusd,dogeusd,shibusd,pepeusd,solusd", 3, True,
            )

    def test_runner_rejects_unregistered_symbols_and_universe_changes(self):
        with self.assertRaisesRegex(ValueError, "market universe differs"):
            validate_preregistered_run(
                "2024-01-01", "2026-11-01",
                "btcusd,ethusd,xrpusd,dogeusd,shibusd,pepeusd,solusd,bonkusd", 3, True,
            )
        with self.assertRaisesRegex(ValueError, "market universe differs"):
            validate_preregistered_run(
                "2024-01-01", "2026-11-01", "btcusd", 3, True,
            )

    def test_runner_rejects_lower_minimum_or_missing_meme_requirement(self):
        symbols = "btcusd,ethusd,xrpusd,dogeusd,shibusd,pepeusd,solusd"
        with self.assertRaisesRegex(ValueError, "minimum market count differs"):
            validate_preregistered_run("2024-01-01", "2026-11-01", symbols, 1, True)
        with self.assertRaisesRegex(ValueError, "meme-market requirement differs"):
            validate_preregistered_run("2024-01-01", "2026-11-01", symbols, 3, False)

    def test_rsi_segment_signal_state_resets_but_indicator_uses_prior_history(self):
        # Start in a falling market so the global RSI state is long. Follow it
        # with seven up and seven down hourly moves, making the RSI neutral at
        # the split boundary. A fresh account must remain flat until a new
        # in-segment entry condition occurs.
        closes = [str(100 - index) for index in range(15)]
        closes.extend(str(value) for value in (87, 88, 89, 90, 91, 92, 93,
                                               92, 91, 90, 89, 88, 87, 86))
        candles = [{"close": value} for value in closes]
        start = 28
        global_signals = make_signals("RSI14_MEAN_REVERSION_LONG_ONLY", candles)
        segment_signals = _signals_for_segment(
            "RSI14_MEAN_REVERSION_LONG_ONLY", candles, start, len(candles),
        )
        self.assertEqual(global_signals[start], 1)
        self.assertEqual(segment_signals[0], 0)
        self.assertEqual(len(segment_signals), len(candles) - start)
        self.assertTrue(set(segment_signals).issubset({0, 1}))

    def test_segment_signal_helper_rejects_invalid_bounds(self):
        candles = [{"close": "100"} for _ in range(60)]
        for start, end in ((-1, 5), (5, 5), (10, 5), (0, 61)):
            with self.subTest(start=start, end=end), self.assertRaises(ValueError):
                _signals_for_segment("SMA20_50_LONG_ONLY", candles, start, end)

    def test_chronological_splits_have_exact_embargoes(self):
        ranges = split_ranges(10000, embargo_bars=50)
        train_start, train_end = ranges["train"]
        validation_start, validation_end = ranges["validation"]
        holdout_start, holdout_end = ranges["holdout"]

        self.assertEqual(train_start, 0)
        self.assertEqual(validation_start - train_end, 50)
        self.assertEqual(holdout_start - validation_end, 50)
        self.assertEqual(holdout_end, 10000)
        self.assertLess(train_end, validation_start)
        self.assertLess(validation_end, holdout_start)

    def test_market_with_any_coverage_gap_is_not_backtested(self):
        result = evaluate_market(
            {"market_symbol": "btcusd"},
            {
                "market_symbol": "btcusd",
                "pair": "BTC/USD",
                "row_count": 5000,
                "dataset_sha256": "a" * 64,
                "coverage_status": "GAPS_DETECTED_BACKTEST_BLOCKED",
                "gap_count": 1,
                "candles": [],
            },
        )
        self.assertEqual(result["promotion_status"], "BLOCKED_GAPS")
        self.assertEqual(result["results"], {})


    def test_backtest_rejects_nonbinary_and_boolean_signals(self):
        for signals in ([2, 0], [-1, 0], [True, 0], [0.0, 1]):
            with self.subTest(signals=signals), self.assertRaisesRegex(ValueError, "signal"):
                backtest(
                    [candle(), candle()], signals,
                    fee_bps=Decimal("16"), half_spread_bps=Decimal("5"),
                    slippage_bps=Decimal("10"),
                )

    def test_backtest_rejects_nonfinite_and_impossible_ohlcv(self):
        invalid_candles = (
            [{**candle(), "open": "NaN"}, candle()],
            [candle(), {**candle(), "close": "Infinity"}],
            [candle(), {**candle(), "volume": "-1"}],
            [candle(), {**candle(), "high": "99"}],
            [candle(), {**candle(), "low": "101"}],
            [candle(), {**candle(), "open": True}],
        )
        for candles in invalid_candles:
            with self.subTest(candles=candles), self.assertRaises(ValueError):
                backtest(
                    candles, [0, 1],
                    fee_bps=Decimal("16"), half_spread_bps=Decimal("5"),
                    slippage_bps=Decimal("10"),
                )

    def test_backtest_rejects_invalid_execution_cost_assumptions(self):
        invalid_costs = (
            {"fee_bps": Decimal("-1"), "half_spread_bps": Decimal("5"), "slippage_bps": Decimal("10")},
            {"fee_bps": Decimal("NaN"), "half_spread_bps": Decimal("5"), "slippage_bps": Decimal("10")},
            {"fee_bps": Decimal("10000"), "half_spread_bps": Decimal("5"), "slippage_bps": Decimal("10")},
            {"fee_bps": Decimal("16"), "half_spread_bps": Decimal("5000"), "slippage_bps": Decimal("5000")},
            {"fee_bps": Decimal("16"), "half_spread_bps": Decimal("5"), "slippage_bps": Decimal("Infinity")},
        )
        for costs in invalid_costs:
            with self.subTest(costs=costs), self.assertRaises(ValueError):
                backtest([candle(), candle()], [0, 1], **costs)


class WalkForwardFoldTests(unittest.TestCase):
    def test_five_folds_are_chronological_disjoint_and_embargoed(self):
        folds = plan_walk_forward_folds(10000)
        self.assertEqual(len(folds), 5)
        self.assertEqual(folds[0]["train_start"], 0)
        self.assertGreaterEqual(folds[0]["train_end"], 1500)
        for index, fold in enumerate(folds):
            self.assertEqual(fold["fold_id"], f"wf-{index + 1:02d}")
            self.assertEqual(fold["liquidation_index"], fold["test_end"])
            self.assertGreaterEqual(fold["test_start"] - fold["train_end"], 50)
            self.assertGreaterEqual(fold["test_end"] - fold["test_start"], 500)
            if index:
                self.assertGreaterEqual(
                    fold["test_start"] - folds[index - 1]["liquidation_index"] - 1,
                    50,
                )
                self.assertGreaterEqual(fold["train_end"], folds[index - 1]["test_end"])

    def test_five_fold_plan_ends_with_a_reserved_liquidation_candle(self):
        folds = plan_walk_forward_folds(6000)
        self.assertEqual(folds[-1]["liquidation_index"], 5349)
        self.assertLess(folds[-1]["test_end"], 5400)
        self.assertEqual(folds[-1]["train_end"], folds[-1]["test_start"] - 50)

    def test_fold_planner_rejects_boolean_and_short_history(self):
        for value in (True, 5999, 0, -1):
            with self.subTest(value=value), self.assertRaises(ValueError):
                plan_walk_forward_folds(value)

    def test_fold_backtest_forces_realized_flat_terminal_state(self):
        candles = [candle() for _ in range(100)]
        result = _backtest_walk_forward_fold(
            candles, 10, 50, [1] * 40, initial_target=1,
            fee_bps=Decimal("16"), half_spread_bps=Decimal("5"),
            slippage_bps=Decimal("10"),
        )
        self.assertEqual(result["terminal_position_status"], "FLAT")
        self.assertIsNotNone(result["net_return_pct"])
        self.assertEqual(result["return_valuation"], "REALIZED_NET_AFTER_COSTS_TERMINAL_FLAT")
        self.assertEqual(Decimal(result["open_position_at_end"]), Decimal("0"))

    def test_market_evaluation_uses_only_five_fold_oos_results(self):
        candles = [candle() for _ in range(6000)]
        dataset = {
            "market_symbol": "btcusd",
            "pair": "BTC/USD",
            "row_count": len(candles),
            "first_open_timestamp": 1,
            "last_close_timestamp": 2,
            "dataset_sha256": "a" * 64,
            "raw_page_sha256": "b" * 64,
            "page_count": 1,
            "coverage_status": "CONTIGUOUS",
            "gap_count": 0,
            "candles": candles,
        }
        result = evaluate_market({"market_symbol": "btcusd"}, dataset, bootstrap_replicates=1000)
        self.assertEqual(len(result["walk_forward_folds"]), 5)
        self.assertEqual(result["final_holdout"], {
            "start_index": 5400, "end_index": 6000,
            "status": "RESERVED_UNTOUCHED_NOT_EVALUATED",
        })
        self.assertTrue(all(f["test_end"] <= 5349 for f in result["walk_forward_folds"]))
        self.assertEqual(result["walk_forward_status"],
                         "FIVE_OOS_FOLDS_STATISTICAL_SCREEN_COMPUTED_FINAL_HOLDOUT_UNTOUCHED")
        self.assertEqual(result["cost_assumptions"]["two_x_fee_bps_per_side"], "32")
        self.assertEqual(result["results"]["walk_forward_folds"], result["walk_forward_folds"])
        for fold in result["walk_forward_folds"]:
            self.assertEqual(fold["liquidation_index"], fold["test_end"])
            self.assertIn("SMA20_50_LONG_ONLY", fold["strategies"])
            for item in list(fold["strategies"].values()) + [
                {"base_costs": fold["buy_hold_base_costs"],
                 "two_x_costs": fold["buy_hold_two_x_costs"]}
            ]:
                self.assertEqual(item["base_costs"]["terminal_position_status"], "FLAT")
                self.assertEqual(item["base_costs"]["return_valuation"],
                                 "REALIZED_NET_AFTER_COSTS_TERMINAL_FLAT")
                self.assertIsNotNone(item["base_costs"]["net_return_pct"])
                self.assertEqual(item["two_x_costs"]["terminal_position_status"], "FLAT")
                self.assertIsNotNone(item["two_x_costs"]["net_return_pct"])
                if "cost_sensitivity" in item:
                    self.assertEqual(len(item["cost_sensitivity"]), 20)
                    self.assertEqual(len(item["market_impact_sensitivity"]), 20)
                    two_x_five_pct = next(
                        row for row in item["cost_sensitivity"]
                        if row["cost_multiplier"] == "2" and row["participation"] == "0.05"
                    )
                    one_x_five_pct = next(
                        row for row in item["cost_sensitivity"]
                        if row["cost_multiplier"] == "1" and row["participation"] == "0.05"
                    )
                    zero_impact_five_pct = next(
                        row for row in item["market_impact_sensitivity"]
                        if row["market_impact_surcharge_bps_per_side"] == "0"
                        and row["participation"] == "0.05"
                    )
                    self.assertEqual(two_x_five_pct["net_return_pct"],
                                     item["two_x_costs"]["net_return_pct"])
                    self.assertEqual(one_x_five_pct["net_return_pct"],
                                     item["base_costs"]["net_return_pct"])
                    self.assertEqual(zero_impact_five_pct["net_return_pct"],
                                     item["base_costs"]["net_return_pct"])
        self.assertNotIn("holdout", result["results"])
        self.assertEqual(result["registered_trial_count"], 2)
        self.assertIn("promotion_screens", result)
        self.assertEqual(set(result["promotion_screens"]), {"SMA20_50_LONG_ONLY", "RSI14_MEAN_REVERSION_LONG_ONLY"})
        for screen in result["promotion_screens"].values():
            self.assertIn(screen["status"], {
                "REJECT_OR_RESEARCH_MORE",
                "BLOCKED_STATISTICAL_EVIDENCE_INCOMPLETE",
                "ELIGIBLE_FOR_INDEPENDENT_HUMAN_REVIEW_NOT_PROVEN_PROFITABLE",
            })

    def test_fold_backtest_maps_full_history_availability_mask_to_segment(self):
        candles = [candle("100", "100") for _ in range(6)]
        availability = [True, True, False, False, True, True]
        result = _backtest_walk_forward_fold(
            candles, 1, 4, [1, 0, 0], initial_target=1,
            fee_bps=Decimal("0"), half_spread_bps=Decimal("0"),
            slippage_bps=Decimal("0"),
            execution_allowed_at_open=availability,
        )
        self.assertEqual(result["fill_count"], 2)
        self.assertEqual(result["closed_cycles"], 1)
        self.assertEqual(result["terminal_position_status"], "FLAT")
        self.assertEqual(result["final_equity"], "10000.00")

    def test_fold_backtest_rejects_mask_for_different_full_history_length(self):
        candles = [candle() for _ in range(30)]
        with self.assertRaisesRegex(ValueError, "full candle history"):
            _backtest_walk_forward_fold(
                candles, 10, 20, [0] * 10, initial_target=0,
                fee_bps=Decimal("16"), half_spread_bps=Decimal("5"),
                slippage_bps=Decimal("10"),
                execution_allowed_at_open=[True] * 29,
            )

    def test_fold_backtest_rejects_missing_liquidation_bar_or_bad_signal_count(self):
        candles = [candle() for _ in range(30)]
        with self.assertRaisesRegex(ValueError, "bounds or signals"):
            _backtest_walk_forward_fold(
                candles, 10, 30, [0] * 20, initial_target=0,
                fee_bps=Decimal("16"), half_spread_bps=Decimal("5"),
                slippage_bps=Decimal("10"),
            )




class GlobalTrialUniverseTests(unittest.TestCase):
    def test_global_trial_screen_requires_all_registered_trial_series(self):
        from research_runner import _evaluate_market_promotion_screens
        with self.assertRaisesRegex(ValueError, "all registered market-strategy trial series"):
            _evaluate_market_promotion_screens(
                [{} for _ in range(5)],
                dataset_sha256="a" * 64,
                cost_model_sha256="b" * 64,
                strategy_config_sha256="c" * 64,
                registered_trial_count=4,
                trial_registry_sha256="e" * 64,
                trial_series_by_fold=[[] for _ in range(5)],
                bootstrap_replicates=1000,
            )


if __name__ == "__main__":
    unittest.main()


class CostSensitivityTests(unittest.TestCase):
    def test_masked_market_evaluation_uses_same_availability_in_all_replays_and_blocks_promotion(self):
        candles = [candle() for _ in range(30)]
        for index, row in enumerate(candles):
            row["open_timestamp"] = index * 3600
            row["timestamp"] = (index + 1) * 3600
        # Each of five short folds receives a complete mask with one blocked
        # OOS open and an executable liquidation open.
        availability = [True] * len(candles)
        availability[2] = False
        fold_plan = [
            {"fold_id": f"wf-{index + 1:02d}", "train_start": 0,
             "train_end": max(0, start - 1), "test_start": start,
             "test_end": start + 2, "liquidation_index": start + 2}
            for index, start in enumerate((1, 5, 9, 13, 17))
        ]
        dataset = {
            "market_symbol": "btcusd", "pair": "BTC/USD",
            "row_count": len(candles), "first_open_timestamp": 0,
            "last_close_timestamp": len(candles) * 3600,
            "dataset_sha256": "a" * 64, "raw_page_sha256": "b" * 64,
            "page_count": 1, "coverage_status": "CONTIGUOUS",
            "gap_count": 0, "candles": candles,
        }
        mask = {
            "status": "MARKET_ORDER_AVAILABILITY_MASK_BUILT_V1",
            "source_evidence_authentication": "NOT_PERFORMED_BY_MASK_MODULE",
            "market_symbol": "btcusd",
            "pair": "BTC/USD",
            "status_timeline_sha256": "c" * 64,
            "status_semantics_versions": ["BITSTAMP_MARKETS_API_V2_PRE_2026_11_09_EXPLICIT"],
            "status_evidence_source_ids": ["official-status-ledger"],
            "candle_count": len(candles),
            "status_interval_count": 1,
            "coverage_start_timestamp": 0,
            "coverage_end_timestamp": len(candles) * 3600,
            "execution_allowed_at_open": availability,
            "blocked_open_timestamps": [
                row["open_timestamp"] for row, allowed in zip(candles, availability)
                if not allowed
            ],
        }
        result = evaluate_market(
            {"market_symbol": "btcusd"}, dataset,
            fold_plan=fold_plan,
            execution_availability_mask=mask,
            compute_promotion=True,
        )
        self.assertEqual(
            result["execution_availability"],
            "CALLER_SUPPLIED_MASK_APPLIED_SOURCE_AUTHENTICATION_EXTERNAL",
        )
        self.assertEqual(len(result["execution_availability_mask_sha256"]), 64)
        self.assertEqual(result["execution_status_timeline_sha256"], "c" * 64)
        self.assertEqual(
            result["execution_status_semantics_versions"],
            ["BITSTAMP_MARKETS_API_V2_PRE_2026_11_09_EXPLICIT"],
        )
        self.assertEqual(result["execution_mask_market_symbol"], "btcusd")
        self.assertEqual(result["execution_mask_pair"], "BTC/USD")
        self.assertEqual(
            result["walk_forward_status"],
            "FIVE_OOS_FOLDS_EXECUTION_MASK_APPLIED_PROMOTION_BLOCKED_FINAL_HOLDOUT_UNTOUCHED",
        )
        self.assertTrue(all(
            screen["status"] == "BLOCKED_STATISTICAL_EVIDENCE_INCOMPLETE"
            for screen in result["promotion_screens"].values()
        ))
        first_fold = result["walk_forward_folds"][0]
        for costs in [
            item["base_costs"] for item in first_fold["strategies"].values()
        ] + [
            item["two_x_costs"] for item in first_fold["strategies"].values()
        ] + [first_fold["buy_hold_base_costs"], first_fold["buy_hold_two_x_costs"]]:
            self.assertTrue(costs["execution_availability_mask_applied"])
            self.assertEqual(costs["blocked_execution_open_count"], 1)
        for strategy_result in first_fold["strategies"].values():
            self.assertTrue(all(
                row["execution_availability_mask_applied"]
                and row["blocked_execution_open_count"] == 1
                for row in strategy_result["cost_sensitivity"]
            ))
            self.assertTrue(all(
                row["execution_availability_mask_applied"]
                and row["blocked_execution_open_count"] == 1
                for row in strategy_result["market_impact_sensitivity"]
            ))

    def test_evaluate_market_rejects_cross_market_availability_mask(self):
        candles = [candle() for _ in range(30)]
        availability = [True] * len(candles)
        dataset = {
            "market_symbol": "btcusd", "pair": "BTC/USD",
            "row_count": len(candles), "first_open_timestamp": 0,
            "last_close_timestamp": len(candles) * 3600,
            "dataset_sha256": "a" * 64, "raw_page_sha256": "b" * 64,
            "page_count": 1, "coverage_status": "CONTIGUOUS",
            "gap_count": 0, "candles": candles,
        }
        mask = {
            "status": "MARKET_ORDER_AVAILABILITY_MASK_BUILT_V1",
            "source_evidence_authentication": "NOT_PERFORMED_BY_MASK_MODULE",
            "market_symbol": "ethusd", "pair": "ETH/USD",
            "status_timeline_sha256": "c" * 64,
            "status_semantics_versions": ["BITSTAMP_MARKETS_API_V2_PRE_2026_11_09_EXPLICIT"],
            "status_evidence_source_ids": ["official-status-ledger"],
            "candle_count": len(candles), "status_interval_count": 1,
            "coverage_start_timestamp": 0,
            "coverage_end_timestamp": len(candles) * 3600,
            "execution_allowed_at_open": availability,
            "blocked_open_timestamps": [],
        }
        with self.assertRaisesRegex(ValueError, "market identity"):
            evaluate_market({"market_symbol": "btcusd"}, dataset,
                            execution_availability_mask=mask)

    def test_evaluate_market_rejects_mask_with_wrong_candle_coverage(self):
        candles = [candle() for _ in range(30)]
        availability = [True] * len(candles)
        dataset = {
            "market_symbol": "btcusd", "pair": "BTC/USD",
            "row_count": len(candles), "first_open_timestamp": 0,
            "last_close_timestamp": len(candles) * 3600,
            "dataset_sha256": "a" * 64, "raw_page_sha256": "b" * 64,
            "page_count": 1, "coverage_status": "CONTIGUOUS",
            "gap_count": 0, "candles": candles,
        }
        mask = {
            "status": "MARKET_ORDER_AVAILABILITY_MASK_BUILT_V1",
            "source_evidence_authentication": "NOT_PERFORMED_BY_MASK_MODULE",
            "market_symbol": "btcusd", "pair": "BTC/USD",
            "status_timeline_sha256": "c" * 64,
            "status_semantics_versions": ["BITSTAMP_MARKETS_API_V2_PRE_2026_11_09_EXPLICIT"],
            "status_evidence_source_ids": ["official-status-ledger"],
            "candle_count": len(candles), "status_interval_count": 1,
            "coverage_start_timestamp": 3600,
            "coverage_end_timestamp": len(candles) * 3600,
            "execution_allowed_at_open": availability,
            "blocked_open_timestamps": [],
        }
        with self.assertRaisesRegex(ValueError, "coverage"):
            evaluate_market({"market_symbol": "btcusd"}, dataset,
                            execution_availability_mask=mask)

    def test_evaluate_market_rejects_whitespace_only_mask_source_id(self):
        candles = [candle() for _ in range(30)]
        for index, row in enumerate(candles):
            row["open_timestamp"] = index * 3600
            row["timestamp"] = (index + 1) * 3600
        dataset = {
            "market_symbol": "btcusd", "pair": "BTC/USD",
            "row_count": len(candles), "first_open_timestamp": 0,
            "last_close_timestamp": len(candles) * 3600,
            "dataset_sha256": "a" * 64, "raw_page_sha256": "b" * 64,
            "page_count": 1, "coverage_status": "CONTIGUOUS",
            "gap_count": 0, "candles": candles,
        }
        mask = structured_availability_mask(candles, source_ids=["   "])
        with self.assertRaisesRegex(ValueError, "source IDs are invalid"):
            evaluate_market({"market_symbol": "btcusd"}, dataset,
                            execution_availability_mask=mask)

    def test_evaluate_market_rejects_boolean_coverage_timestamp(self):
        candles = [candle() for _ in range(30)]
        for index, row in enumerate(candles):
            row["open_timestamp"] = index * 3600
            row["timestamp"] = (index + 1) * 3600
        dataset = {
            "market_symbol": "btcusd", "pair": "BTC/USD",
            "row_count": len(candles), "first_open_timestamp": 0,
            "last_close_timestamp": len(candles) * 3600,
            "dataset_sha256": "a" * 64, "raw_page_sha256": "b" * 64,
            "page_count": 1, "coverage_status": "CONTIGUOUS",
            "gap_count": 0, "candles": candles,
        }
        mask = structured_availability_mask(candles)
        mask["coverage_start_timestamp"] = False
        with self.assertRaisesRegex(ValueError, "coverage timestamps are invalid"):
            evaluate_market({"market_symbol": "btcusd"}, dataset,
                            execution_availability_mask=mask)

    def test_evaluate_market_rejects_boolean_blocked_open_timestamp(self):
        candles = [candle() for _ in range(30)]
        for index, row in enumerate(candles):
            row["open_timestamp"] = index * 3600
            row["timestamp"] = (index + 1) * 3600
        dataset = {
            "market_symbol": "btcusd", "pair": "BTC/USD",
            "row_count": len(candles), "first_open_timestamp": 0,
            "last_close_timestamp": len(candles) * 3600,
            "dataset_sha256": "a" * 64, "raw_page_sha256": "b" * 64,
            "page_count": 1, "coverage_status": "CONTIGUOUS",
            "gap_count": 0, "candles": candles,
        }
        availability = [False] + [True] * (len(candles) - 1)
        mask = structured_availability_mask(candles, availability=availability)
        mask["blocked_open_timestamps"] = [False]
        with self.assertRaisesRegex(ValueError, "blocked-open index"):
            evaluate_market({"market_symbol": "btcusd"}, dataset,
                            execution_availability_mask=mask)

    def test_evaluate_market_rejects_boolean_status_interval_count(self):
        candles = [candle() for _ in range(30)]
        for index, row in enumerate(candles):
            row["open_timestamp"] = index * 3600
            row["timestamp"] = (index + 1) * 3600
        dataset = {
            "market_symbol": "btcusd", "pair": "BTC/USD",
            "row_count": len(candles), "first_open_timestamp": 0,
            "last_close_timestamp": len(candles) * 3600,
            "dataset_sha256": "a" * 64, "raw_page_sha256": "b" * 64,
            "page_count": 1, "coverage_status": "CONTIGUOUS",
            "gap_count": 0, "candles": candles,
        }
        mask = structured_availability_mask(candles)
        mask["status_interval_count"] = True
        with self.assertRaisesRegex(ValueError, "counts do not match"):
            evaluate_market({"market_symbol": "btcusd"}, dataset,
                            execution_availability_mask=mask)

    def test_runner_accepts_more_than_32_sources_across_multiple_status_intervals(self):
        candles = [candle() for _ in range(30)]
        for index, row in enumerate(candles):
            row["open_timestamp"] = index * 3600
            row["timestamp"] = (index + 1) * 3600
        dataset = {
            "market_symbol": "btcusd", "pair": "BTC/USD",
            "row_count": len(candles), "first_open_timestamp": 0,
            "last_close_timestamp": len(candles) * 3600,
            "dataset_sha256": "a" * 64, "raw_page_sha256": "b" * 64,
            "page_count": 1, "coverage_status": "CONTIGUOUS",
            "gap_count": 0, "candles": candles,
        }
        mask = structured_availability_mask(
            candles,
            source_ids=[f"status-source-{index:02d}" for index in range(33)],
        )
        mask["status_interval_count"] = 2
        fold_plan = [
            {"fold_id": f"wf-{index + 1:02d}", "train_start": 0,
             "train_end": max(0, start - 1), "test_start": start,
             "test_end": start + 2, "liquidation_index": start + 2}
            for index, start in enumerate((1, 5, 9, 13, 17))
        ]
        result = evaluate_market(
            {"market_symbol": "btcusd"}, dataset,
            fold_plan=fold_plan,
            execution_availability_mask=mask,
            compute_promotion=False,
        )
        self.assertEqual(
            result["execution_availability"],
            "CALLER_SUPPLIED_MASK_APPLIED_SOURCE_AUTHENTICATION_EXTERNAL",
        )
    def test_evaluate_market_rejects_unknown_or_missing_status_semantics_version(self):
        candles = [candle() for _ in range(30)]
        for index, row in enumerate(candles):
            row["open_timestamp"] = index * 3600
            row["timestamp"] = (index + 1) * 3600
        dataset = {
            "market_symbol": "btcusd", "pair": "BTC/USD",
            "row_count": len(candles), "first_open_timestamp": 0,
            "last_close_timestamp": len(candles) * 3600,
            "dataset_sha256": "a" * 64, "raw_page_sha256": "b" * 64,
            "page_count": 1, "coverage_status": "CONTIGUOUS",
            "gap_count": 0, "candles": candles,
        }
        mask = structured_availability_mask(candles)
        mask["status_semantics_versions"] = ["LEGACY_GUESS"]
        with self.assertRaisesRegex(ValueError, "semantics versions are invalid"):
            evaluate_market({"market_symbol": "btcusd"}, dataset,
                            execution_availability_mask=mask)
        mask = structured_availability_mask(candles)
        mask.pop("status_semantics_versions")
        with self.assertRaisesRegex(ValueError, "schema is invalid"):
            evaluate_market({"market_symbol": "btcusd"}, dataset,
                            execution_availability_mask=mask)

    def test_cost_sensitivity_matrix_forwards_the_same_availability_mask(self):
        candles = [candle() for _ in range(20)]
        mask = [True] * 20
        mask[4] = False
        with patch("research_runner._backtest_walk_forward_fold", wraps=_backtest_walk_forward_fold) as mocked:
            _cost_sensitivity_matrix(
                candles, 2, 10, [0] * 8,
                base_spread=Decimal("5"), base_slippage=Decimal("10"),
                execution_allowed_at_open=mask,
            )
        self.assertEqual(mocked.call_count, 20)
        self.assertTrue(all(call.kwargs["execution_allowed_at_open"] is mask for call in mocked.call_args_list))

    def test_impact_sensitivity_matrix_forwards_the_same_availability_mask(self):
        candles = [candle() for _ in range(20)]
        mask = [True] * 20
        mask[4] = False
        with patch("research_runner._backtest_walk_forward_fold", wraps=_backtest_walk_forward_fold) as mocked:
            _market_impact_sensitivity_matrix(
                candles, 2, 10, [0] * 8,
                base_spread=Decimal("5"), base_slippage=Decimal("10"),
                execution_allowed_at_open=mask,
            )
        self.assertEqual(mocked.call_count, 20)
        self.assertTrue(all(call.kwargs["execution_allowed_at_open"] is mask for call in mocked.call_args_list))

    def test_cost_sensitivity_grid_has_twenty_frozen_scenarios(self):
        candles = [candle() for _ in range(100)]
        signals = [1] * 40
        grid = _cost_sensitivity_matrix(
            candles, 10, 50, signals,
            base_spread=Decimal("5"), base_slippage=Decimal("10"),
        )
        keys = {(row["cost_multiplier"], row["participation"]) for row in grid}
        self.assertEqual(len(grid), 20)
        self.assertEqual(len(keys), 20)
        self.assertEqual(keys.__contains__(("2", "0.05")), True)
        self.assertTrue(all(row["terminal_position_status"] == "FLAT" for row in grid))
        base_at_1x_5pct = next(row for row in grid
                               if row["cost_multiplier"] == "1" and row["participation"] == "0.05")
        zero_impact = next(row for row in _market_impact_sensitivity_matrix(
            candles, 10, 50, signals,
            base_spread=Decimal("5"), base_slippage=Decimal("10"),
        ) if row["market_impact_surcharge_bps_per_side"] == "0"
          and row["participation"] == "0.05")
        self.assertEqual(base_at_1x_5pct["net_return_pct"], zero_impact["net_return_pct"])

    def test_participation_is_validated_and_changes_capacity(self):
        candles = [candle(volume="100") for _ in range(8)]
        signals = [1, 1, 1, 1, 0, 0, 0, 0]
        kwargs = {
            "fee_bps": Decimal("0"), "half_spread_bps": Decimal("0"),
            "slippage_bps": Decimal("0"),
        }
        low = backtest(candles, signals, participation=Decimal("0.01"), **kwargs)
        high = backtest(candles, signals, participation=Decimal("0.10"), **kwargs)
        self.assertLess(Decimal(low["turnover"]), Decimal(high["turnover"]))
        for value in (Decimal("0"), Decimal("1.01"), True):
            with self.subTest(value=value), self.assertRaises(ValueError):
                backtest(candles, signals, participation=value, **kwargs)

    def test_market_impact_matrix_has_twenty_uncalibrated_scenarios(self):
        candles = [candle() for _ in range(100)]
        grid = _market_impact_sensitivity_matrix(
            candles, 10, 50, [1] * 40,
            base_spread=Decimal("5"), base_slippage=Decimal("10"),
        )
        keys = {
            (row["market_impact_surcharge_bps_per_side"], row["participation"])
            for row in grid
        }
        self.assertEqual(len(grid), 20)
        self.assertEqual(len(keys), 20)
        self.assertIn(("20", "0.05"), keys)
        self.assertTrue(all(row["terminal_position_status"] == "FLAT" for row in grid))

    def test_additive_impact_surcharge_reduces_net_return(self):
        candles = [candle(volume="1000") for _ in range(8)]
        signals = [1, 1, 1, 1, 0, 0, 0, 0]
        kwargs = {
            "fee_bps": Decimal("0"), "half_spread_bps": Decimal("0"),
            "slippage_bps": Decimal("0"), "participation": Decimal("0.10"),
        }
        zero = backtest(candles, signals, market_impact_bps=Decimal("0"), **kwargs)
        impact = backtest(candles, signals, market_impact_bps=Decimal("20"), **kwargs)
        self.assertLess(Decimal(impact["net_return_pct"]), Decimal(zero["net_return_pct"]))
        self.assertEqual(impact["fill_count"], zero["fill_count"])
        with self.assertRaisesRegex(ValueError, "market_impact_bps"):
            backtest(candles, signals, market_impact_bps=Decimal("-1"), **kwargs)


