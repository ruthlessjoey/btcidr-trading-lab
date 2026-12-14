from __future__ import annotations

import unittest
from decimal import Decimal
from types import SimpleNamespace

from markets.research.run_spot_template_research import (
    MAX_EXPLORATORY_MARKETS,
    _drawdown_pct,
    _strategy_summary,
    run_exploratory_research,
)


class ExploratoryTemplateResearchTests(unittest.TestCase):
    def test_drawdown_uses_compounded_gross_returns(self):
        rows = (
            SimpleNamespace(gross_return_bps=Decimal("100")),
            SimpleNamespace(gross_return_bps=Decimal("-400")),
        )
        result = _drawdown_pct(rows)
        self.assertGreater(result, Decimal("3.9"))
        self.assertLess(result, Decimal("4.1"))

    def test_summary_reports_break_even_cost_not_claimed_net_profit(self):
        rows = (
            SimpleNamespace(gross_return_bps=Decimal("100")),
            SimpleNamespace(gross_return_bps=Decimal("-50")),
        )
        summary = _strategy_summary([("BTCUSDT", rows)])
        self.assertEqual(summary["closed_trades"], 2)
        self.assertEqual(summary["wins"], 1)
        self.assertEqual(summary["gross_expectancy_bps_per_trade"], "25")
        self.assertEqual(summary["break_even_all_in_round_trip_cost_bps"], "25")

    def test_runner_bounds_market_count_and_keeps_outputs_aggregate_only(self):
        scan = SimpleNamespace(
            eligible_count=2,
            results=(
                SimpleNamespace(symbol="BTCUSDT", market_eligible_for_research_screen=True),
                SimpleNamespace(symbol="ETHUSDT", market_eligible_for_research_screen=True),
            ),
        )
        history = SimpleNamespace(
            histories=(
                SimpleNamespace(symbol="BTCUSDT", accepted=True, candles=(object(),)),
                SimpleNamespace(symbol="ETHUSDT", accepted=False, candles=()),
            ),
            total_closed_candles=25,
            dataset_sha256="a" * 64,
        )
        calls = []

        def fake_scan(max_listing_probes):
            self.assertEqual(max_listing_probes, 200)
            return scan

        def fake_history(symbols, interval, limit):
            self.assertEqual(symbols, ("BTCUSDT", "ETHUSDT"))
            self.assertEqual(interval, "1d")
            self.assertEqual(limit, 30)
            return history

        def fake_simulator(*args):
            calls.append(args[0].strategy_id)
            return SimpleNamespace(trades=())

        result = run_exploratory_research(
            max_markets=2,
            interval="1d",
            candle_limit=30,
            scan_fn=fake_scan,
            history_fn=fake_history,
            simulate_fn=fake_simulator,
        )
        self.assertEqual(len(calls), 6)
        self.assertEqual(result["market_strategy_arms_run"], 6)
        self.assertEqual(result["history_symbols_accepted"], 1)
        self.assertNotIn("BTCUSDT", str(result))
        self.assertFalse(result["net_profitability_established"])
        self.assertFalse(result["paper_eligible"])

    def test_market_cap_cannot_exceed_reviewed_bound(self):
        with self.assertRaisesRegex(ValueError, "max_markets"):
            run_exploratory_research(max_markets=MAX_EXPLORATORY_MARKETS + 1)


if __name__ == "__main__":
    unittest.main()
