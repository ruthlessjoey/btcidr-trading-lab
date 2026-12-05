from __future__ import annotations

import hashlib
import json
import unittest

from markets.research.rule_contract import (
    RuleCondition,
    RuleGroup,
    StrategyRuleSet,
    compile_rule_plan,
)


def parameter_document():
    return json.dumps({
        "schema_version": 1,
        "parameters": {
            "entry.volume_multiple": {"value": 2.5, "unit": "ratio"},
            "exit.stop_distance": {"value": 0.04, "unit": "fraction"},
        },
    }, sort_keys=True, separators=(",", ":")).encode("utf-8")


def rule_set():
    return StrategyRuleSet(
        strategy_id="volume_ignition",
        schema_version=1,
        entry=RuleGroup("all", (
            RuleCondition("volume.multiple", "gte", "entry.volume_multiple", "ratio"),
        )),
        exit=RuleGroup("any", (
            RuleCondition("price.drawdown", "gte", "exit.stop_distance", "fraction"),
        )),
        invalidation=RuleGroup("all", (
            RuleCondition("market.integrity", "eq", "entry.volume_multiple", "ratio"),
        )),
    )


class TypedRuleContractTests(unittest.TestCase):
    def setUp(self):
        self.parameters = parameter_document()
        self.digest = hashlib.sha256(self.parameters).hexdigest()

    def test_compiles_frozen_parameters_to_deterministic_plan(self):
        result = compile_rule_plan(rule_set(), self.parameters, self.digest)
        repeated = compile_rule_plan(rule_set(), self.parameters, self.digest)
        self.assertEqual(result, repeated)
        self.assertEqual(result.parameter_sha256, self.digest)
        self.assertEqual(result.referenced_parameter_keys, (
            "entry.volume_multiple", "exit.stop_distance"
        ))
        self.assertFalse(result.paper_eligible)
        self.assertFalse(result.execution_authorized)
        self.assertIn('"value":"2.5"', result.canonical_plan_json)

    def test_condition_order_does_not_change_canonical_plan(self):
        item = rule_set()
        extra = RuleCondition("volume.rate", "gt", "entry.volume_multiple", "ratio")
        ordered = StrategyRuleSet(
            item.strategy_id, 1,
            RuleGroup("all", (item.entry.conditions[0], extra)),
            item.exit, item.invalidation,
        )
        reversed_order = StrategyRuleSet(
            item.strategy_id, 1,
            RuleGroup("all", (extra, item.entry.conditions[0])),
            item.exit, item.invalidation,
        )
        self.assertEqual(
            compile_rule_plan(ordered, self.parameters, self.digest).rule_plan_sha256,
            compile_rule_plan(reversed_order, self.parameters, self.digest).rule_plan_sha256,
        )

    def test_parameter_digest_mismatch_fails_closed(self):
        with self.assertRaises(ValueError):
            compile_rule_plan(rule_set(), self.parameters, "0" * 64)

    def test_missing_parameter_reference_fails_closed(self):
        item = rule_set()
        bad = StrategyRuleSet(
            item.strategy_id, 1,
            RuleGroup("all", (RuleCondition("volume.multiple", "gte", "entry.missing", "ratio"),)),
            item.exit, item.invalidation,
        )
        with self.assertRaisesRegex(ValueError, "unbound parameter"):
            compile_rule_plan(bad, self.parameters, self.digest)

    def test_unit_mismatch_fails_closed(self):
        item = rule_set()
        bad = StrategyRuleSet(
            item.strategy_id, 1,
            RuleGroup("all", (RuleCondition("volume.multiple", "gte", "entry.volume_multiple", "fraction"),)),
            item.exit, item.invalidation,
        )
        with self.assertRaisesRegex(ValueError, "unit mismatch"):
            compile_rule_plan(bad, self.parameters, self.digest)

    def test_unknown_operator_and_empty_group_are_rejected(self):
        item = rule_set()
        bad = StrategyRuleSet(
            item.strategy_id, 1,
            RuleGroup("all", (RuleCondition("volume.multiple", "crosses", "entry.volume_multiple", "ratio"),)),
            item.exit, item.invalidation,
        )
        with self.assertRaises(ValueError):
            compile_rule_plan(bad, self.parameters, self.digest)
        bad_empty = StrategyRuleSet(item.strategy_id, 1, RuleGroup("all", ()), item.exit, item.invalidation)
        with self.assertRaises(ValueError):
            compile_rule_plan(bad_empty, self.parameters, self.digest)

    def test_invalid_parameter_document_schema_is_rejected(self):
        invalid = b'{"parameters":{"x":{"unit":"ratio","value":1}},"schema_version":2}'
        digest = hashlib.sha256(invalid).hexdigest()
        with self.assertRaises(ValueError):
            compile_rule_plan(rule_set(), invalid, digest)

    def test_unreferenced_parameter_is_rejected(self):
        payload = json.loads(self.parameters)
        payload["parameters"]["unused.parameter"] = {"value": 7, "unit": "count"}
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        digest = hashlib.sha256(raw).hexdigest()
        with self.assertRaisesRegex(ValueError, "unreferenced"):
            compile_rule_plan(rule_set(), raw, digest)

    def test_boolean_parameter_is_rejected_as_numeric(self):
        invalid = b'{"parameters":{"entry.volume_multiple":{"unit":"ratio","value":true},"exit.stop_distance":{"unit":"fraction","value":0.04}},"schema_version":1}'
        digest = hashlib.sha256(invalid).hexdigest()
        with self.assertRaises(ValueError):
            compile_rule_plan(rule_set(), invalid, digest)


if __name__ == "__main__":
    unittest.main()
