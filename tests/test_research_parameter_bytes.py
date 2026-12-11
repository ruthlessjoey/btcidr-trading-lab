from __future__ import annotations

import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from hashlib import sha256

from markets.research.cost_model import COST_MODEL_SHA256
from markets.research.parameter_bytes import (
    MAX_PARAMETER_BYTES,
    verify_hypothesis_parameters,
    verify_parameter_bytes,
)
from markets.research.strategy_hypotheses import StrategyHypothesis

UTC = timezone.utc
REGISTERED = datetime(2026, 1, 1, tzinfo=UTC)
EVALUATION = REGISTERED + timedelta(days=1)


def hypothesis(parameter_sha256):
    return StrategyHypothesis(
        strategy_id="volume_ignition",
        hypothesis_id="volume-a",
        version=1,
        market_scope="solana_spot_long_only",
        timeframe_seconds=300,
        max_holding_seconds=3600,
        cooldown_seconds=60,
        entry_conditions=("frozen volume condition",),
        exit_conditions=("frozen exit condition",),
        invalidation_conditions=("frozen invalidation condition",),
        parameter_sha256=parameter_sha256,
        cost_model_id="round_trip_costs_v1",
        cost_model_sha256=COST_MODEL_SHA256,
        risk_policy_id="paper_risk_v1",
        source_rights_evidence_id="rights-record-001",
        registered_at_utc=REGISTERED,
        evaluation_started_at_utc=EVALUATION,
        test_plan_id="walk_forward_plan_v1",
    )


class ParameterBytesTests(unittest.TestCase):
    def setUp(self):
        self.canonical = b'{"cooldown_seconds":60,"enabled":true,"entry_threshold":1.25}'
        self.digest = sha256(self.canonical).hexdigest()

    def test_exact_canonical_bytes_verify(self):
        result = verify_parameter_bytes(self.canonical, self.digest)
        self.assertEqual(result.sha256, self.digest)
        self.assertEqual(result.byte_length, len(self.canonical))

    def test_hypothesis_parameter_digest_is_enforced(self):
        result = verify_hypothesis_parameters(hypothesis(self.digest), self.canonical)
        self.assertEqual(result.sha256, self.digest)

    def test_digest_mismatch_is_rejected(self):
        with self.assertRaises(ValueError):
            verify_parameter_bytes(self.canonical, "b" * 64)

    def test_hypothesis_digest_mismatch_is_rejected(self):
        with self.assertRaises(ValueError):
            verify_hypothesis_parameters(hypothesis("b" * 64), self.canonical)

    def test_whitespace_noncanonical_json_is_rejected(self):
        with self.assertRaises(ValueError):
            verify_parameter_bytes(b'{ "enabled": true }', sha256(b'{ "enabled": true }').hexdigest())

    def test_unsorted_keys_are_rejected(self):
        raw = b'{"z":1,"a":2}'
        with self.assertRaises(ValueError):
            verify_parameter_bytes(raw, sha256(raw).hexdigest())

    def test_duplicate_object_keys_are_rejected(self):
        raw = b'{"a":1,"a":2}'
        with self.assertRaises(ValueError):
            verify_parameter_bytes(raw, sha256(raw).hexdigest())

    def test_nonstandard_nan_is_rejected(self):
        raw = b'{"value":NaN}'
        with self.assertRaises(ValueError):
            verify_parameter_bytes(raw, sha256(raw).hexdigest())

    def test_non_object_or_empty_root_is_rejected(self):
        for raw in (b'[]', b'null', b'{}'):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                verify_parameter_bytes(raw, sha256(raw).hexdigest())

    def test_invalid_utf8_is_rejected(self):
        with self.assertRaises(ValueError):
            verify_parameter_bytes(b'{"x":"' + bytes([255]) + b'"}', "a" * 64)

    def test_size_limit_is_enforced(self):
        raw = b'{"x":"' + (b"a" * MAX_PARAMETER_BYTES) + b'"}'
        with self.assertRaises(ValueError):
            verify_parameter_bytes(raw, "a" * 64)

    def test_non_bytes_input_is_rejected(self):
        with self.assertRaises(TypeError):
            verify_parameter_bytes(bytearray(self.canonical), self.digest)

    def test_noncanonical_hypothesis_is_rejected_before_binding(self):
        bad = replace(hypothesis(self.digest), entry_conditions=(" ",))
        with self.assertRaises(ValueError):
            verify_hypothesis_parameters(bad, self.canonical)


if __name__ == "__main__":
    unittest.main()
