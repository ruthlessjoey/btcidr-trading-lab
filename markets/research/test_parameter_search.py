"""Offline tests for the fixed preregistered parameter-search protocol."""
from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch
import unittest

from ..candles import Candle
from .ohlcv_simulator import SimulationCostAssumptions
from .parameter_search import (
    DEFAULT_EMBARGO_BARS,
    ENTRY_SCALE_BPS,
    MAX_PARAMETER_TRIALS,
    RISK_PRESETS,
    FrozenTrainingSelection,
    MarketBoundary,
    MarketSlice,
    ResearchEvidenceRefs,
    TrainingSearchPolicy,
    ValidationPolicy,
    build_preregistered_trial_registry,
    cost_assumptions_sha256,
    run_training_only_search,
    split_chronological_history,
    validate_frozen_candidate,
)


def candles(count: int, start: int = 0) -> tuple[Candle, ...]:
    rows = []
    for index in range(count):
        close = 100.0 + (index % 7) / 10.0
        rows.append(Candle(
            start + index * 14400,
            close,
            close + 1.0,
            close - 1.0,
            close,
            1000.0,
        ))
    return tuple(rows)


def evidence_refs() -> ResearchEvidenceRefs:
    return ResearchEvidenceRefs(
        dataset_sha256="1" * 64,
        source_rights_evidence_sha256="2" * 64,
        point_in_time_universe_evidence_sha256="3" * 64,
        cost_evidence_sha256="4" * 64,
    )


def cost_map(market_ids=("BTCUSDT",)):
    return {
        market_id: SimulationCostAssumptions(
            fee_cost_bps=Decimal("10"),
            spread_cost_bps=Decimal("5"),
            slippage_cost_bps=Decimal("5"),
            market_impact_cost_bps=Decimal("2"),
            assumption_id="synthetic_test_costs_v1",
        )
        for market_id in market_ids
    }


class ParameterSearchTests(unittest.TestCase):
    def test_registry_is_fixed_deterministic_and_hash_pinned(self):
        first = build_preregistered_trial_registry()
        second = build_preregistered_trial_registry()
        self.assertEqual(first.trial_count, MAX_PARAMETER_TRIALS)
        self.assertEqual(first.trial_count, 6 * len(ENTRY_SCALE_BPS) * len(RISK_PRESETS))
        self.assertEqual(first.sha256, second.sha256)
        self.assertEqual(first.canonical_bytes, second.canonical_bytes)
        self.assertEqual(len({item.trial_id for item in first.trials}), MAX_PARAMETER_TRIALS)
        self.assertTrue(all(not item.compiled_plan.paper_eligible for item in first.trials))
        self.assertTrue(all(not item.compiled_plan.execution_authorized for item in first.trials))

    def test_registry_contains_exact_scale_and_risk_grid(self):
        registry = build_preregistered_trial_registry()
        self.assertEqual({item.entry_scale_bps for item in registry.trials}, set(ENTRY_SCALE_BPS))
        self.assertEqual(
            {(item.stop_loss_bps, item.take_profit_bps) for item in registry.trials},
            set(RISK_PRESETS),
        )
        for item in registry.trials:
            self.assertEqual(item.max_holding_bars, 10)
            self.assertEqual(item.cooldown_bars, 1)

    def test_chronological_split_keeps_two_embargoes_out_of_all_partitions(self):
        rows = candles(1000)
        split = split_chronological_history(rows)
        self.assertEqual(len(split.training), 600)
        self.assertEqual(len(split.validation), 190)
        self.assertEqual(len(split.holdout), 190)
        self.assertEqual(split.embargo_bars, DEFAULT_EMBARGO_BARS)
        self.assertEqual(split.training[-1], rows[599])
        self.assertEqual(split.validation[0], rows[610])
        self.assertEqual(split.validation[-1], rows[799])
        self.assertEqual(split.holdout[0], rows[810])
        self.assertEqual(split.holdout[-1], rows[-1])
        self.assertGreater(split.validation[0].open_time_s, split.training[-1].open_time_s)
        self.assertGreater(split.holdout[0].open_time_s, split.validation[-1].open_time_s)

    def test_split_rejects_gaps_and_short_history(self):
        rows = list(candles(400))
        rows[200] = Candle(
            rows[200].open_time_s + 1, rows[200].open, rows[200].high,
            rows[200].low, rows[200].close, rows[200].volume,
        )
        with self.assertRaisesRegex(ValueError, "evenly spaced"):
            split_chronological_history(rows)
        with self.assertRaisesRegex(ValueError, "too short"):
            split_chronological_history(candles(100))

    def test_training_search_runs_fixed_trials_and_does_not_force_selection(self):
        registry = build_preregistered_trial_registry()
        market = MarketSlice("BTCUSDT", candles(100))
        result = run_training_only_search(
            registry,
            (market,),
            cost_map(),
            evidence_refs(),
            policy=TrainingSearchPolicy(
                minimum_markets=2,
                minimum_trades_per_market=5,
                minimum_total_trades=10,
            ),
        )
        self.assertEqual(result.trial_count, MAX_PARAMETER_TRIALS)
        self.assertEqual(result.evaluated_trials, MAX_PARAMETER_TRIALS)
        self.assertEqual(len(result.training_metrics), MAX_PARAMETER_TRIALS)
        self.assertIsNone(result.selection)
        self.assertEqual(result.status, "NO_POSITIVE_TRAINING_CANDIDATE")
        self.assertFalse(result.paper_eligible)
        self.assertFalse(result.execution_authorized)

    def test_training_search_requires_exact_cost_coverage(self):
        registry = build_preregistered_trial_registry()
        with self.assertRaisesRegex(ValueError, "exactly"):
            run_training_only_search(
                registry,
                (MarketSlice("BTCUSDT", candles(100)),),
                {},
                evidence_refs(),
                policy=TrainingSearchPolicy(1, 1, 1),
            )

    def test_cost_assumptions_digest_binds_components(self):
        first = cost_map()
        second = cost_map()
        self.assertEqual(cost_assumptions_sha256(first), cost_assumptions_sha256(second))
        changed = cost_map()
        changed["BTCUSDT"] = SimulationCostAssumptions(
            Decimal("11"), Decimal("5"), Decimal("5"), Decimal("2"), "synthetic_test_costs_v1"
        )
        self.assertNotEqual(cost_assumptions_sha256(first), cost_assumptions_sha256(changed))

    def test_validation_rejects_registry_mismatch_before_evaluation(self):
        registry = build_preregistered_trial_registry()
        training = candles(120)
        from .parameter_search import FrozenTrainingSelection, MarketBoundary
        costs = cost_map()
        frozen = FrozenTrainingSelection(
            registry_sha256="0" * 64,
            trial_count=MAX_PARAMETER_TRIALS,
            selected_trial_id=registry.trials[0].trial_id,
            dataset_sha256=evidence_refs().dataset_sha256,
            training_data_sha256="5" * 64,
            cost_assumptions_sha256=cost_assumptions_sha256(costs),
            evidence=evidence_refs(),
            market_ids=("BTCUSDT",),
            boundaries=(MarketBoundary("BTCUSDT", training[-1].open_time_s, 14400),),
            embargo_bars=DEFAULT_EMBARGO_BARS,
            cost_assumption_ids=("synthetic_test_costs_v1",),
        )
        with self.assertRaisesRegex(ValueError, "registry differs"):
            validate_frozen_candidate(
                registry,
                frozen,
                (MarketSlice("BTCUSDT", candles(100, start=training[-1].open_time_s + 11 * 14400)),),
                costs,
                evidence_refs(),
                policy=ValidationPolicy(),
            )


    def test_validation_pass_is_preliminary_and_never_promotes_or_consumes_holdout(self):
        registry = build_preregistered_trial_registry()
        training_rows = candles(80)
        validation_rows = candles(
            60,
            start=training_rows[-1].open_time_s + 11 * 14400,
        )
        costs = cost_map()
        selection = FrozenTrainingSelection(
            registry_sha256=registry.sha256,
            trial_count=registry.trial_count,
            selected_trial_id=registry.trials[0].trial_id,
            dataset_sha256=evidence_refs().dataset_sha256,
            training_data_sha256="5" * 64,
            cost_assumptions_sha256=cost_assumptions_sha256(costs),
            evidence=evidence_refs(),
            market_ids=("BTCUSDT",),
            boundaries=(MarketBoundary(
                "BTCUSDT", training_rows[-1].open_time_s, 14400
            ),),
            embargo_bars=DEFAULT_EMBARGO_BARS,
            cost_assumption_ids=("synthetic_test_costs_v1",),
        )
        net_returns = [Decimal("10")] * 59 + [Decimal("-10")]
        simulated = SimpleNamespace(
            trades=tuple(
                SimpleNamespace(net_return_bps=value)
                for value in net_returns
            )
        )
        policy = ValidationPolicy(
            minimum_markets=1,
            minimum_trades_per_market=60,
            minimum_total_trades=60,
        )
        with patch(
            "markets.research.parameter_search.simulate_compiled_plan",
            return_value=simulated,
        ):
            report = validate_frozen_candidate(
                registry,
                selection,
                (MarketSlice("BTCUSDT", validation_rows),),
                costs,
                evidence_refs(),
                policy=policy,
            )
        self.assertEqual(
            report.status,
            "PRELIMINARY_SINGLE_SPLIT_METRICS_PASS_FULL_WALK_FORWARD_REQUIRED",
        )
        self.assertTrue(report.basic_metrics_passed)
        self.assertTrue(report.familywise_significance_passed)
        self.assertFalse(report.final_holdout_consumed)
        self.assertFalse(report.promotion_eligible)
        self.assertFalse(report.paper_eligible)
        self.assertFalse(report.execution_authorized)

    def test_validation_rejects_cost_change_and_embargo_violation(self):
        registry = build_preregistered_trial_registry()
        training_rows = candles(80)
        costs = cost_map()
        selection = FrozenTrainingSelection(
            registry_sha256=registry.sha256,
            trial_count=registry.trial_count,
            selected_trial_id=registry.trials[0].trial_id,
            dataset_sha256=evidence_refs().dataset_sha256,
            training_data_sha256="5" * 64,
            cost_assumptions_sha256=cost_assumptions_sha256(costs),
            evidence=evidence_refs(),
            market_ids=("BTCUSDT",),
            boundaries=(MarketBoundary(
                "BTCUSDT", training_rows[-1].open_time_s, 14400
            ),),
            embargo_bars=DEFAULT_EMBARGO_BARS,
            cost_assumption_ids=("synthetic_test_costs_v1",),
        )
        valid_rows = candles(
            60, start=training_rows[-1].open_time_s + 11 * 14400
        )
        changed_costs = cost_map()
        changed_costs["BTCUSDT"] = SimulationCostAssumptions(
            Decimal("11"), Decimal("5"), Decimal("5"), Decimal("2"),
            "synthetic_test_costs_v1",
        )
        with self.assertRaisesRegex(ValueError, "cost assumptions differ"):
            validate_frozen_candidate(
                registry, selection, (MarketSlice("BTCUSDT", valid_rows),),
                changed_costs, evidence_refs(),
            )
        overlapping_rows = candles(
            60, start=training_rows[-1].open_time_s + 5 * 14400
        )
        with self.assertRaisesRegex(ValueError, "embargo"):
            validate_frozen_candidate(
                registry, selection, (MarketSlice("BTCUSDT", overlapping_rows),),
                costs, evidence_refs(),
            )

if __name__ == "__main__":
    unittest.main()
