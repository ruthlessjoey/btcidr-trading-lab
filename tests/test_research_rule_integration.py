from __future__ import annotations

import hashlib
import json
import unittest

from markets.candles import Candle
from markets.research.feature_calculations import calculate_feature
from markets.research.rule_contract import (
    RuleCondition,
    RuleGroup,
    StrategyRuleSet,
    compile_rule_plan,
)
from markets.research.rule_evaluator import evaluate_compiled_rule_plan


class CompilerFeatureEvaluatorIntegrationTests(unittest.TestCase):
    def test_real_compiler_output_flows_through_feature_calculation_and_evaluator(self):
        parameters = json.dumps({
            "schema_version": 1,
            "parameters": {
                "entry_return_floor": {"value": 50, "unit": "bps"},
                "exit_body_floor": {"value": -50, "unit": "bps"},
                "invalidation_location_floor": {"value": 1000, "unit": "bps"},
            },
        }, sort_keys=True, separators=(",", ":")).encode("utf-8")
        parameter_digest = hashlib.sha256(parameters).hexdigest()

        rules = StrategyRuleSet(
            strategy_id="volume_ignition",
            schema_version=1,
            entry=RuleGroup("all", (
                RuleCondition("close_return_bps_1", "gt", "entry_return_floor", "bps"),
            )),
            exit=RuleGroup("all", (
                RuleCondition("candle_body_bps_1", "lt", "exit_body_floor", "bps"),
            )),
            invalidation=RuleGroup("all", (
                RuleCondition("close_location_bps_1", "lte", "invalidation_location_floor", "bps"),
            )),
        )
        compiled = compile_rule_plan(rules, parameters, parameter_digest)
        self.assertFalse(compiled.paper_eligible)
        self.assertFalse(compiled.execution_authorized)

        candles = [
            Candle(300, 100, 101, 99, 100, 10),
            Candle(600, 100, 103, 100, 102, 12),
        ]
        values = [
            calculate_feature(candles, "close_return_bps_1"),
            calculate_feature(candles, "candle_body_bps_1"),
            calculate_feature(candles, "close_location_bps_1"),
        ]
        result = evaluate_compiled_rule_plan(compiled, values)

        self.assertTrue(result.entry_satisfied)
        self.assertFalse(result.exit_satisfied)
        self.assertFalse(result.invalidation_satisfied)
        self.assertEqual(result.rule_plan_sha256, compiled.rule_plan_sha256)
        self.assertEqual(result.parameter_sha256, compiled.parameter_sha256)
        self.assertEqual(result.basis_open_time_s, candles[-1].open_time_s)
        self.assertFalse(result.paper_eligible)
        self.assertFalse(result.execution_authorized)

    def test_compiler_rejects_unknown_feature_ids_before_plan_creation(self):
        parameters = json.dumps({
            "schema_version": 1,
            "parameters": {
                "entry_floor": {"value": 50, "unit": "bps"},
                "exit_floor": {"value": -50, "unit": "bps"},
                "invalidation_floor": {"value": 1000, "unit": "bps"},
            },
        }, sort_keys=True, separators=(",", ":")).encode("utf-8")
        digest = hashlib.sha256(parameters).hexdigest()
        rules = StrategyRuleSet(
            "volume_ignition", 1,
            RuleGroup("all", (RuleCondition("unlisted_feature", "gt", "entry_floor", "bps"),)),
            RuleGroup("all", (RuleCondition("candle_body_bps_1", "lt", "exit_floor", "bps"),)),
            RuleGroup("all", (RuleCondition("close_location_bps_1", "lte", "invalidation_floor", "bps"),)),
        )
        with self.assertRaisesRegex(ValueError, "authoritative feature catalog"):
            compile_rule_plan(rules, parameters, digest)

    def test_compiler_rejects_feature_unit_mismatch_before_plan_creation(self):
        parameters = json.dumps({
            "schema_version": 1,
            "parameters": {
                "entry_floor": {"value": 50, "unit": "bps"},
                "exit_floor": {"value": -50, "unit": "bps"},
                "invalidation_floor": {"value": 1000, "unit": "bps"},
            },
        }, sort_keys=True, separators=(",", ":")).encode("utf-8")
        digest = hashlib.sha256(parameters).hexdigest()
        rules = StrategyRuleSet(
            "volume_ignition", 1,
            RuleGroup("all", (RuleCondition("volume_ratio_bps_20", "gt", "entry_floor", "bps"),)),
            RuleGroup("all", (RuleCondition("candle_body_bps_1", "lt", "exit_floor", "bps"),)),
            RuleGroup("all", (RuleCondition("close_location_bps_1", "lte", "invalidation_floor", "bps"),)),
        )
        with self.assertRaisesRegex(ValueError, "does not match feature catalog"):
            compile_rule_plan(rules, parameters, digest)

    def test_compiler_output_is_rejected_if_execution_flags_are_mutated(self):
        parameters = json.dumps({
            "schema_version": 1,
            "parameters": {
                "entry_floor": {"value": 50, "unit": "bps"},
                "exit_floor": {"value": -50, "unit": "bps"},
                "invalidation_floor": {"value": 1000, "unit": "bps"},
            },
        }, sort_keys=True, separators=(",", ":")).encode("utf-8")
        digest = hashlib.sha256(parameters).hexdigest()
        rules = StrategyRuleSet(
            "volume_ignition", 1,
            RuleGroup("all", (RuleCondition("close_return_bps_1", "gt", "entry_floor", "bps"),)),
            RuleGroup("all", (RuleCondition("candle_body_bps_1", "lt", "exit_floor", "bps"),)),
            RuleGroup("all", (RuleCondition("close_location_bps_1", "lte", "invalidation_floor", "bps"),)),
        )
        compiled = compile_rule_plan(rules, parameters, digest)
        object.__setattr__(compiled, "execution_authorized", True)
        candles = [
            Candle(300, 100, 101, 99, 100, 10),
            Candle(600, 100, 103, 100, 102, 12),
        ]
        values = [
            calculate_feature(candles, "close_return_bps_1"),
            calculate_feature(candles, "candle_body_bps_1"),
            calculate_feature(candles, "close_location_bps_1"),
        ]
        with self.assertRaisesRegex(ValueError, "execution-disabled"):
            evaluate_compiled_rule_plan(compiled, values)


if __name__ == "__main__":
    unittest.main()
