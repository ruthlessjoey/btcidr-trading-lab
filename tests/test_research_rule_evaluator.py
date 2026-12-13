import hashlib
import json
import unittest
from types import SimpleNamespace
from decimal import Decimal
import hashlib
import json

from markets.candles import Candle
from markets.research.feature_calculations import calculate_features
from markets.research.rule_contract import (
    RuleCondition, RuleGroup, StrategyRuleSet, compile_rule_plan,
)

from markets.research.feature_calculations import FeatureValue
from markets.research.rule_evaluator import (
    RuleEvaluationError,
    evaluate_compiled_rule_plan,
    evaluate_compiled_rule_plan_from_candles,
    evaluate_rule_plan,
)


def build_plan(groups=None):
    plan = {
        "schema_version": 1,
        "strategy_id": "volume_ignition",
        "parameter_sha256": "a" * 64,
        "groups": groups or {
            "entry": {
                "mode": "all",
                "conditions": [
                    {"feature_id": "close_return_bps_1", "operator": "gt",
                     "parameter_key": "return_floor", "value": "50", "unit": "bps"},
                    {"feature_id": "volume_ratio_bps_20", "operator": "gte",
                     "parameter_key": "volume_floor", "value": "15000", "unit": "ratio_bps"},
                ],
            },
            "exit": {
                "mode": "any",
                "conditions": [
                    {"feature_id": "candle_body_bps_1", "operator": "lt",
                     "parameter_key": "body_floor", "value": "-50", "unit": "bps"},
                ],
            },
            "invalidation": {
                "mode": "all",
                "conditions": [
                    {"feature_id": "close_location_bps_1", "operator": "lte",
                     "parameter_key": "location_floor", "value": "1000", "unit": "bps"},
                ],
            },
        },
    }
    for group in plan["groups"].values():
        group["conditions"].sort(
            key=lambda item: (
                item["feature_id"], item["operator"], item["parameter_key"], item["unit"]
            )
        )
    encoded = json.dumps(plan, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return encoded, hashlib.sha256(encoded.encode("utf-8")).hexdigest(), plan["parameter_sha256"]


BASIS_OPEN = 1260
BASIS_HASH = "c" * 64


def fv(feature_id, value, unit, observations, basis_open=BASIS_OPEN, basis_hash=BASIS_HASH):
    return FeatureValue(feature_id, Decimal(str(value)), unit, observations, basis_open, basis_hash)


def features():
    return [
        fv("close_return_bps_1", "100", "bps", 2),
        fv("volume_ratio_bps_20", "20000", "ratio_bps", 21),
        fv("candle_body_bps_1", "500", "bps", 1),
        fv("close_location_bps_1", "7500", "bps", 1),
    ]


class RuleEvaluatorTests(unittest.TestCase):
    def test_compiled_plan_contract_is_accepted_without_execution_authority(self):
        encoded, rule_hash, parameter_hash = build_plan()
        compiled = SimpleNamespace(
            strategy_id="volume_ignition", schema_version=1,
            parameter_sha256=parameter_hash, rule_plan_sha256=rule_hash,
            canonical_plan_json=encoded, execution_authorized=False, paper_eligible=False,
        )
        result = evaluate_compiled_rule_plan(compiled, features())
        self.assertTrue(result.entry_satisfied)

    def test_compiled_plan_with_execution_flags_or_mismatched_identity_is_rejected(self):
        encoded, rule_hash, parameter_hash = build_plan()
        compiled = SimpleNamespace(
            strategy_id="volume_ignition", schema_version=1,
            parameter_sha256=parameter_hash, rule_plan_sha256=rule_hash,
            canonical_plan_json=encoded, execution_authorized=True, paper_eligible=False,
        )
        with self.assertRaisesRegex(RuleEvaluationError, "execution-disabled"):
            evaluate_compiled_rule_plan(compiled, features())
        compiled.execution_authorized = False
        compiled.strategy_id = "breakout_retest"
        with self.assertRaisesRegex(RuleEvaluationError, "does not match"):
            evaluate_compiled_rule_plan(compiled, features())

    def test_hash_pinned_plan_evaluates_all_three_groups(self):
        encoded, rule_hash, parameter_hash = build_plan()
        result = evaluate_rule_plan(encoded, rule_hash, parameter_hash, features())
        self.assertTrue(result.entry_satisfied)
        self.assertFalse(result.exit_satisfied)
        self.assertFalse(result.invalidation_satisfied)
        self.assertFalse(result.paper_eligible)
        self.assertFalse(result.execution_authorized)
        self.assertEqual(len(result.condition_results), 4)
        self.assertEqual(result.basis_open_time_s, BASIS_OPEN)
        self.assertEqual(result.basis_candle_sha256, BASIS_HASH)

    def test_any_group_succeeds_when_one_condition_matches(self):
        groups = {
            "entry": {"mode": "any", "conditions": [
                {"feature_id": "close_return_bps_1", "operator": "gt",
                 "parameter_key": "return_floor", "value": "50", "unit": "bps"},
                {"feature_id": "volume_ratio_bps_20", "operator": "gt",
                 "parameter_key": "volume_floor", "value": "30000", "unit": "ratio_bps"},
            ]},
            "exit": {"mode": "all", "conditions": [
                {"feature_id": "candle_body_bps_1", "operator": "lt",
                 "parameter_key": "body_floor", "value": "-50", "unit": "bps"},
            ]},
            "invalidation": {"mode": "all", "conditions": [
                {"feature_id": "close_location_bps_1", "operator": "lt",
                 "parameter_key": "location_floor", "value": "1000", "unit": "bps"},
            ]},
        }
        encoded, rule_hash, parameter_hash = build_plan(groups)
        result = evaluate_rule_plan(encoded, rule_hash, parameter_hash, features())
        self.assertTrue(result.entry_satisfied)

    def test_all_comparison_operators(self):
        cases = [
            ("gt", False), ("gte", True), ("lt", False),
            ("lte", True), ("eq", True), ("ne", False),
        ]
        for operator, expected in cases:
            with self.subTest(operator=operator):
                groups = {
                    "entry": {"mode": "all", "conditions": [
                        {"feature_id": "close_return_bps_1", "operator": operator,
                         "parameter_key": "return_floor", "value": "2", "unit": "bps"},
                    ]},
                    "exit": {"mode": "all", "conditions": [
                        {"feature_id": "candle_body_bps_1", "operator": "gt",
                         "parameter_key": "body_floor", "value": "0", "unit": "bps"},
                    ]},
                    "invalidation": {"mode": "all", "conditions": [
                        {"feature_id": "close_location_bps_1", "operator": "gt",
                         "parameter_key": "location_floor", "value": "0", "unit": "bps"},
                    ]},
                }
                encoded, rule_hash, parameter_hash = build_plan(groups)
                data = [
                    fv("close_return_bps_1", "2", "bps", 2),
                    fv("candle_body_bps_1", "1", "bps", 1),
                    fv("close_location_bps_1", "1", "bps", 1),
                ]
                result = evaluate_rule_plan(encoded, rule_hash, parameter_hash, data)
                self.assertEqual(result.entry_satisfied, expected)

    def test_rule_digest_mismatch_is_rejected(self):
        encoded, _, parameter_hash = build_plan()
        with self.assertRaisesRegex(RuleEvaluationError, "digest mismatch"):
            evaluate_rule_plan(encoded, "b" * 64, parameter_hash, features())

    def test_parameter_digest_mismatch_is_rejected(self):
        encoded, rule_hash, _ = build_plan()
        with self.assertRaisesRegex(RuleEvaluationError, "preregistered digest"):
            evaluate_rule_plan(encoded, rule_hash, "b" * 64, features())

    def test_noncanonical_json_is_rejected(self):
        encoded, _, parameter_hash = build_plan()
        raw = " " + encoded
        with self.assertRaisesRegex(RuleEvaluationError, "not canonical"):
            evaluate_rule_plan(raw, hashlib.sha256(raw.encode()).hexdigest(), parameter_hash, features())

    def test_duplicate_json_keys_are_rejected(self):
        raw = '{"schema_version":1,"schema_version":1}'
        with self.assertRaisesRegex(RuleEvaluationError, "duplicate JSON"):
            evaluate_rule_plan(raw, hashlib.sha256(raw.encode()).hexdigest(), "a" * 64, [])

    def test_unknown_feature_and_unit_mismatch_are_rejected(self):
        groups = {
            "entry": {"mode": "all", "conditions": [
                {"feature_id": "invented_feature", "operator": "gt",
                 "parameter_key": "threshold", "value": "1", "unit": "bps"},
            ]},
            "exit": {"mode": "all", "conditions": [
                {"feature_id": "candle_body_bps_1", "operator": "gt",
                 "parameter_key": "body_floor", "value": "0", "unit": "bps"},
            ]},
            "invalidation": {"mode": "all", "conditions": [
                {"feature_id": "close_location_bps_1", "operator": "gt",
                 "parameter_key": "location_floor", "value": "0", "unit": "bps"},
            ]},
        }
        encoded, rule_hash, parameter_hash = build_plan(groups)
        with self.assertRaisesRegex(RuleEvaluationError, "unsupported feature"):
            evaluate_rule_plan(encoded, rule_hash, parameter_hash, [])
        groups["entry"]["conditions"][0]["feature_id"] = "volume_ratio_bps_20"
        groups["entry"]["conditions"][0]["unit"] = "bps"
        encoded, rule_hash, parameter_hash = build_plan(groups)
        with self.assertRaisesRegex(RuleEvaluationError, "unit mismatch"):
            evaluate_rule_plan(encoded, rule_hash, parameter_hash, [])

    def test_missing_extra_duplicate_and_malformed_feature_inputs_are_rejected(self):
        encoded, rule_hash, parameter_hash = build_plan()
        data = features()
        with self.assertRaisesRegex(RuleEvaluationError, "missing"):
            evaluate_rule_plan(encoded, rule_hash, parameter_hash, data[:-1])
        with self.assertRaisesRegex(RuleEvaluationError, "extra"):
            evaluate_rule_plan(encoded, rule_hash, parameter_hash, data + [
                fv("atr_bps_14", "100", "bps", 15)
            ])
        with self.assertRaisesRegex(RuleEvaluationError, "duplicate feature"):
            evaluate_rule_plan(encoded, rule_hash, parameter_hash, data + [data[0]])
        wrong_unit = data.copy()
        wrong_unit[0] = fv("close_return_bps_1", "100", "ratio_bps", 2)
        with self.assertRaisesRegex(RuleEvaluationError, "unit mismatch"):
            evaluate_rule_plan(encoded, rule_hash, parameter_hash, wrong_unit)

    def test_features_from_different_basis_candles_are_rejected(self):
        encoded, rule_hash, parameter_hash = build_plan()
        data = features()
        data[-1] = fv("close_location_bps_1", "7500", "bps", 1, BASIS_OPEN + 300, "d" * 64)
        with self.assertRaisesRegex(RuleEvaluationError, "one exact basis candle"):
            evaluate_rule_plan(encoded, rule_hash, parameter_hash, data)

    def test_invalid_observation_count_and_non_decimal_value_are_rejected(self):
        encoded, rule_hash, parameter_hash = build_plan()
        data = features()
        data[0] = fv("close_return_bps_1", "100", "bps", 1)
        with self.assertRaisesRegex(RuleEvaluationError, "observation count"):
            evaluate_rule_plan(encoded, rule_hash, parameter_hash, data)
        data = features()
        data[0] = FeatureValue("close_return_bps_1", 100.0, "bps", 2, BASIS_OPEN, BASIS_HASH)
        with self.assertRaisesRegex(RuleEvaluationError, "finite Decimal"):
            evaluate_rule_plan(encoded, rule_hash, parameter_hash, data)


class CompilerFeatureEvaluatorIntegrationTests(unittest.TestCase):
    def _compile(self, entry_feature="close_return_bps_1", entry_unit="bps"):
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
            RuleGroup("all", (RuleCondition(entry_feature, "gt", "entry_floor", entry_unit),)),
            RuleGroup("all", (RuleCondition("candle_body_bps_1", "lt", "exit_floor", "bps"),)),
            RuleGroup("all", (RuleCondition("close_location_bps_1", "lte", "invalidation_floor", "bps"),)),
        )
        return compile_rule_plan(rules, parameters, digest)

    def _features(self):
        candles = [
            Candle(300, 100, 101, 99, 100, 10),
            Candle(600, 100, 103, 100, 102, 12),
        ]
        values = calculate_features(candles, (
            "close_return_bps_1",
            "candle_body_bps_1",
            "close_location_bps_1",
        ))
        return candles, values

    def test_actual_compiler_output_flows_through_features_and_evaluator(self):
        compiled = self._compile()
        candles, values = self._features()
        result = evaluate_compiled_rule_plan(compiled, values)
        self.assertTrue(result.entry_satisfied)
        self.assertFalse(result.exit_satisfied)
        self.assertFalse(result.invalidation_satisfied)
        self.assertEqual(result.rule_plan_sha256, compiled.rule_plan_sha256)
        self.assertEqual(result.parameter_sha256, compiled.parameter_sha256)
        self.assertEqual(result.basis_open_time_s, candles[-1].open_time_s)
        self.assertFalse(result.paper_eligible)
        self.assertFalse(result.execution_authorized)

    def test_one_call_candle_pipeline_calculates_and_evaluates_compiled_plan(self):
        compiled = self._compile()
        candles, _ = self._features()
        result = evaluate_compiled_rule_plan_from_candles(compiled, candles)
        self.assertTrue(result.entry_satisfied)
        self.assertFalse(result.paper_eligible)
        self.assertFalse(result.execution_authorized)
        self.assertEqual(result.basis_open_time_s, candles[-1].open_time_s)

    def test_one_call_pipeline_rejects_compiled_plan_with_mutated_authorization(self):
        compiled = self._compile()
        object.__setattr__(compiled, "paper_eligible", True)
        candles, _ = self._features()
        with self.assertRaisesRegex(RuleEvaluationError, "execution-disabled"):
            evaluate_compiled_rule_plan_from_candles(compiled, candles)

    def test_compiler_rejects_unknown_feature_ids_before_plan_creation(self):
        with self.assertRaisesRegex(ValueError, "authoritative feature catalog"):
            self._compile(entry_feature="unlisted_feature")

    def test_compiler_rejects_feature_unit_mismatch_before_plan_creation(self):
        with self.assertRaisesRegex(ValueError, "does not match feature catalog"):
            self._compile(entry_feature="volume_ratio_bps_20", entry_unit="bps")

    def test_evaluator_rejects_compiled_plan_with_mutated_execution_flag(self):
        compiled = self._compile()
        object.__setattr__(compiled, "execution_authorized", True)
        _, values = self._features()
        with self.assertRaisesRegex(RuleEvaluationError, "execution-disabled"):
            evaluate_compiled_rule_plan(compiled, values)


if __name__ == "__main__":
    unittest.main()
