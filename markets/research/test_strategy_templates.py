from __future__ import annotations

import unittest

from markets.research.portfolio_allocator import SUPPORTED_STRATEGIES
from markets.research.strategy_templates import (
    compile_all_strategy_templates,
    compile_strategy_template,
)


class StrategyTemplateTests(unittest.TestCase):
    def test_registry_covers_every_supported_strategy_exactly_once(self):
        templates = compile_all_strategy_templates()
        self.assertEqual(tuple(item.strategy_id for item in templates), tuple(sorted(SUPPORTED_STRATEGIES)))
        self.assertEqual(len(templates), 6)

    def test_every_template_compiles_to_frozen_execution_disabled_plan(self):
        for template in compile_all_strategy_templates():
            with self.subTest(strategy=template.strategy_id):
                self.assertEqual(template.version, 1)
                self.assertTrue(template.description)
                self.assertEqual(len(template.parameter_sha256), 64)
                self.assertEqual(template.compiled_plan.parameter_sha256, template.parameter_sha256)
                self.assertFalse(template.compiled_plan.paper_eligible)
                self.assertFalse(template.compiled_plan.execution_authorized)
                self.assertTrue(template.compiled_plan.rule_plan_sha256)

    def test_compilation_is_byte_and_digest_deterministic(self):
        for strategy_id in sorted(SUPPORTED_STRATEGIES):
            with self.subTest(strategy=strategy_id):
                first = compile_strategy_template(strategy_id)
                second = compile_strategy_template(strategy_id)
                self.assertEqual(first.parameter_bytes, second.parameter_bytes)
                self.assertEqual(first.parameter_sha256, second.parameter_sha256)
                self.assertEqual(first.compiled_plan.canonical_plan_json, second.compiled_plan.canonical_plan_json)
                self.assertEqual(first.compiled_plan.rule_plan_sha256, second.compiled_plan.rule_plan_sha256)

    def test_unknown_strategy_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "unsupported strategy_id"):
            compile_strategy_template("martingale")

    def test_parameter_keys_are_unique_and_fully_bound(self):
        for template in compile_all_strategy_templates():
            with self.subTest(strategy=template.strategy_id):
                self.assertEqual(
                    set(template.compiled_plan.referenced_parameter_keys),
                    set(__import__("json").loads(template.parameter_bytes)["parameters"]),
                )


if __name__ == "__main__":
    unittest.main()
