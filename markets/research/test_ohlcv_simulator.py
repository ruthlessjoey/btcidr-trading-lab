from __future__ import annotations

import hashlib
import json
import unittest
from decimal import Decimal
from types import SimpleNamespace

from markets.candles import Candle
from markets.research.ohlcv_simulator import (
    SimulationCostAssumptions,
    SimulationError,
    SimulationPolicy,
    simulate_compiled_plan,
)


def compiled_plan():
    plan = {
        "schema_version": 1,
        "strategy_id": "volume_ignition",
        "parameter_sha256": "a" * 64,
        "groups": {
            "entry": {"mode": "all", "conditions": [
                {"feature_id": "close_return_bps_1", "operator": "gt",
                 "parameter_key": "entry_floor", "value": "0", "unit": "bps"},
            ]},
            "exit": {"mode": "any", "conditions": [
                {"feature_id": "close_return_bps_1", "operator": "lt",
                 "parameter_key": "exit_floor", "value": "0", "unit": "bps"},
            ]},
            "invalidation": {"mode": "all", "conditions": [
                {"feature_id": "close_location_bps_1", "operator": "lt",
                 "parameter_key": "invalid_floor", "value": "0", "unit": "bps"},
            ]},
        },
    }
    encoded = json.dumps(plan, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return SimpleNamespace(
        strategy_id="volume_ignition",
        schema_version=1,
        parameter_sha256=plan["parameter_sha256"],
        rule_plan_sha256=hashlib.sha256(encoded.encode()).hexdigest(),
        canonical_plan_json=encoded,
        execution_authorized=False,
        paper_eligible=False,
    )


def base_candles():
    rows = [Candle(i * 60, 100, 100.5, 99.5, 100, 100) for i in range(21)]
    rows.append(Candle(21 * 60, 100, 101.5, 99.9, 101, 120))
    return rows


def assumptions(**changes):
    values = dict(
        fee_cost_bps=Decimal("10"),
        spread_cost_bps=Decimal("5"),
        slippage_cost_bps=Decimal("5"),
        market_impact_cost_bps=Decimal("0"),
        assumption_id="test_cost_assumptions_v1",
    )
    values.update(changes)
    return SimulationCostAssumptions(**values)


class OhlcvSimulatorTests(unittest.TestCase):
    def test_entry_uses_next_open_and_keeps_open_position_unrealized(self):
        rows = base_candles()
        rows.append(Candle(22 * 60, 102, 102.5, 101.5, 102, 100))
        result = simulate_compiled_plan(
            compiled_plan(), rows,
            SimulationPolicy(Decimal("100"), Decimal("200"), 10, 0),
            assumptions(),
        )
        self.assertEqual(result.warmup_bars, 21)
        self.assertEqual(result.open_position.entry_bar_index, 22)
        self.assertEqual(result.open_position.entry_price, Decimal("102.0"))
        self.assertEqual(result.trades, ())
        self.assertFalse(result.paper_eligible)
        self.assertFalse(result.execution_authorized)

    def test_stop_loss_is_applied_and_round_trip_costs_are_subtracted(self):
        rows = base_candles()
        rows.append(Candle(22 * 60, 101, 101.5, 99, 100.5, 100))
        result = simulate_compiled_plan(
            compiled_plan(), rows,
            SimulationPolicy(Decimal("100"), Decimal("200"), 10, 0),
            assumptions(),
        )
        self.assertEqual(len(result.trades), 1)
        trade = result.trades[0]
        self.assertEqual(trade.exit_reason, "STOP_LOSS")
        self.assertEqual(trade.entry_price, Decimal("101.0"))
        self.assertEqual(trade.exit_price, Decimal("99.99"))
        self.assertEqual(trade.gross_return_bps, Decimal("-100.00"))
        self.assertEqual(trade.net_return_bps, Decimal("-120.00"))
        self.assertIsNone(result.open_position)

    def test_if_stop_and_target_both_touch_same_bar_stop_is_assumed_first(self):
        rows = base_candles()
        rows.append(Candle(22 * 60, 101, 104, 98, 102, 100))
        result = simulate_compiled_plan(
            compiled_plan(), rows,
            SimulationPolicy(Decimal("100"), Decimal("200"), 10, 0),
            assumptions(),
        )
        self.assertEqual(result.trades[0].exit_reason, "STOP_LOSS")

    def test_close_based_exit_uses_following_open(self):
        rows = base_candles()
        rows.append(Candle(22 * 60, 101, 102, 100.5, 100.8, 100))
        rows.append(Candle(23 * 60, 100.2, 100.5, 99.9, 100.1, 100))
        result = simulate_compiled_plan(
            compiled_plan(), rows,
            SimulationPolicy(Decimal("500"), Decimal("800"), 10, 0),
            assumptions(),
        )
        self.assertEqual(len(result.trades), 1)
        self.assertEqual(result.trades[0].exit_reason, "RULE_EXIT")
        self.assertEqual(result.trades[0].exit_price, Decimal("100.2"))
        self.assertIsNone(result.open_position)


    def test_take_profit_is_filled_at_the_target(self):
        rows = base_candles()
        rows.append(Candle(22 * 60, 101, 104, 100.5, 103.5, 100))
        result = simulate_compiled_plan(
            compiled_plan(), rows,
            SimulationPolicy(Decimal("100"), Decimal("200"), 10, 0),
            assumptions(),
        )
        self.assertEqual(result.trades[0].exit_reason, "TAKE_PROFIT")
        self.assertEqual(result.trades[0].exit_price, Decimal("103.02"))
        self.assertEqual(result.trades[0].gross_return_bps, Decimal("200.00"))

    def test_gap_through_stop_uses_adverse_open_price(self):
        rows = base_candles()
        rows.append(Candle(22 * 60, 101, 102, 100.5, 101.5, 100))
        rows.append(Candle(23 * 60, 98, 99, 97, 98.5, 100))
        result = simulate_compiled_plan(
            compiled_plan(), rows,
            SimulationPolicy(Decimal("100"), Decimal("200"), 10, 0),
            assumptions(),
        )
        self.assertEqual(result.trades[0].exit_reason, "STOP_GAP")
        self.assertEqual(result.trades[0].exit_price, Decimal("98.0"))

    def test_max_holding_exit_uses_next_candle_open(self):
        rows = base_candles()
        rows.append(Candle(22 * 60, 101, 102, 100.5, 101.5, 100))
        rows.append(Candle(23 * 60, 101.7, 102, 101, 101.8, 100))
        result = simulate_compiled_plan(
            compiled_plan(), rows,
            SimulationPolicy(Decimal("500"), Decimal("800"), 1, 0),
            assumptions(),
        )
        self.assertEqual(len(result.trades), 1)
        self.assertEqual(result.trades[0].exit_reason, "MAX_HOLD")
        self.assertEqual(result.trades[0].exit_price, Decimal("101.7"))

    def test_end_of_data_does_not_force_close_a_pending_rule_exit(self):
        rows = base_candles()
        rows.append(Candle(22 * 60, 101, 102, 100.5, 100.8, 100))
        result = simulate_compiled_plan(
            compiled_plan(), rows,
            SimulationPolicy(Decimal("500"), Decimal("800"), 10, 0),
            assumptions(),
        )
        self.assertEqual(result.trades, ())
        self.assertIsNotNone(result.open_position)
        self.assertTrue(result.pending_exit)

    def test_cooldown_blocks_immediate_reentry_after_stop(self):
        rows = base_candles()
        rows.append(Candle(22 * 60, 101, 101.5, 99, 100.5, 100))
        rows.append(Candle(23 * 60, 100.5, 102, 100.4, 101.5, 100))
        result = simulate_compiled_plan(
            compiled_plan(), rows,
            SimulationPolicy(Decimal("100"), Decimal("200"), 10, 1),
            assumptions(),
        )
        self.assertEqual(len(result.trades), 1)
        self.assertIsNone(result.open_position)
        self.assertFalse(result.pending_entry)


    def test_undefined_feature_skips_entry_and_schedules_open_position_exit(self):
        rows = base_candles()
        rows.append(Candle(22 * 60, 101, 101, 101, 101, 100))
        rows.append(Candle(23 * 60, 101.2, 102, 100.5, 101.5, 100))
        result = simulate_compiled_plan(
            compiled_plan(), rows,
            SimulationPolicy(Decimal("500"), Decimal("800"), 10, 0),
            assumptions(),
        )
        self.assertEqual(len(result.trades), 1)
        self.assertEqual(result.trades[0].exit_reason, "FEATURE_DATA_ERROR")
        self.assertEqual(result.trades[0].exit_price, Decimal("101.2"))
        self.assertIsNone(result.open_position)

    def test_gapped_candles_are_rejected(self):
        rows = base_candles()
        rows.append(Candle(23 * 60, 101, 102, 100, 101, 100))
        with self.assertRaisesRegex(SimulationError, "evenly spaced"):
            simulate_compiled_plan(
                compiled_plan(), rows,
                SimulationPolicy(Decimal("100"), Decimal("200"), 10, 0),
                assumptions(),
            )

    def test_costs_are_required_and_nonnegative(self):
        with self.assertRaisesRegex(SimulationError, "nonnegative"):
            simulate_compiled_plan(
                compiled_plan(), base_candles(),
                SimulationPolicy(Decimal("100"), Decimal("200"), 10, 0),
                assumptions(fee_cost_bps=Decimal("-1")),
            )

    def test_boolean_and_invalid_risk_parameters_are_rejected(self):
        with self.assertRaisesRegex(SimulationError, "stop_loss_bps"):
            simulate_compiled_plan(
                compiled_plan(), base_candles(),
                SimulationPolicy(Decimal("10000"), Decimal("200"), 10, 0),
                assumptions(),
            )
        with self.assertRaisesRegex(SimulationError, "max_holding_bars"):
            simulate_compiled_plan(
                compiled_plan(), base_candles(),
                SimulationPolicy(Decimal("100"), Decimal("200"), True, 0),
                assumptions(),
            )

    def test_missing_volume_is_allowed_when_plan_does_not_reference_volume(self):
        rows = base_candles()
        rows[-2] = Candle(20 * 60, 100, 101.5, 99.9, 101, None)
        # The selected rule does not require volume; OHLCV input may legitimately omit it.
        result = simulate_compiled_plan(
            compiled_plan(), rows,
            SimulationPolicy(Decimal("100"), Decimal("200"), 10, 0),
            assumptions(),
        )
        self.assertIsNotNone(result.open_position)


if __name__ == "__main__":
    unittest.main()
