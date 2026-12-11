import hashlib
import json
import unittest
from types import SimpleNamespace
from decimal import Decimal

from markets.research.feature_calculations import FeatureValue
from markets.research.rule_evaluator import (
    RuleEvaluationError,
    evaluate_compiled_rule_plan,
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


if __name__ == "__main__":
    unittest.main()
