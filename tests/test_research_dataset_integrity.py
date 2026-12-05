from __future__ import annotations

import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from hashlib import sha256

from markets.research.dataset_integrity import (
    ResearchDatasetManifest,
    verify_dataset_stream,
)

UTC = timezone.utc
START = datetime(2026, 1, 1, tzinfo=UTC)
END = START + timedelta(days=1)
CAPTURED = END + timedelta(hours=1)
PAYLOAD = b"timestamp,open,high,low,close,volume\n1,10,11,9,10,100\n"


def manifest(data=PAYLOAD):
    return ResearchDatasetManifest(
        dataset_id="sol-usdc-5m-20260101",
        market_scope="solana_spot_long_only",
        instrument_id="token-pair-001",
        venue_id="dex-pool-001",
        timeframe_seconds=300,
        window_start_utc=START,
        window_end_utc=END,
        captured_at_utc=CAPTURED,
        record_count=1,
        byte_length=len(data),
        data_sha256=sha256(data).hexdigest(),
        source_provider_id="provider-example",
        source_endpoint_id="endpoint-example",
        source_capture_id="capture-example",
        source_rights_evidence_id="rights-record-001",
        schema_version=1,
    )


class DatasetIntegrityTests(unittest.TestCase):
    def test_exact_stream_verifies_and_stays_unadmitted(self):
        result = verify_dataset_stream((PAYLOAD[:10], PAYLOAD[10:]), manifest())
        self.assertTrue(result.integrity_verified)
        self.assertFalse(result.research_admitted)
        self.assertFalse(result.paper_eligible)
        self.assertFalse(result.execution_authorized)
        self.assertEqual(result.data_sha256, sha256(PAYLOAD).hexdigest())
        self.assertEqual(result.byte_length, len(PAYLOAD))
        self.assertEqual(len(result.manifest_sha256), 64)

    def test_chunk_boundaries_do_not_change_digest(self):
        one = verify_dataset_stream((PAYLOAD,), manifest())
        split = verify_dataset_stream(tuple(PAYLOAD[i:i + 3] for i in range(0, len(PAYLOAD), 3)), manifest())
        self.assertEqual(one.data_sha256, split.data_sha256)
        self.assertEqual(one.manifest_sha256, split.manifest_sha256)

    def test_wrong_digest_is_rejected(self):
        with self.assertRaises(ValueError):
            verify_dataset_stream((PAYLOAD,), replace(manifest(), data_sha256="a" * 64))

    def test_short_stream_is_rejected(self):
        with self.assertRaises(ValueError):
            verify_dataset_stream((PAYLOAD[:-1],), manifest())

    def test_long_stream_is_rejected(self):
        with self.assertRaises(ValueError):
            verify_dataset_stream((PAYLOAD, b"x"), manifest())

    def test_non_bytes_chunk_is_rejected(self):
        with self.assertRaises(TypeError):
            verify_dataset_stream((PAYLOAD, "bad"), manifest())

    def test_raw_bytes_argument_is_rejected(self):
        with self.assertRaises(TypeError):
            verify_dataset_stream(PAYLOAD, manifest())

    def test_wrong_manifest_type_is_rejected(self):
        with self.assertRaises(TypeError):
            verify_dataset_stream((PAYLOAD,), object())

    def test_boolean_numeric_fields_are_rejected(self):
        for field in ("timeframe_seconds", "record_count", "byte_length", "schema_version"):
            with self.subTest(field=field), self.assertRaises(ValueError):
                verify_dataset_stream((PAYLOAD,), replace(manifest(), **{field: True}))

    def test_naive_timestamps_are_rejected(self):
        with self.assertRaises(ValueError):
            verify_dataset_stream((PAYLOAD,), replace(manifest(), captured_at_utc=datetime(2026, 1, 2)))

    def test_invalid_window_is_rejected(self):
        with self.assertRaises(ValueError):
            verify_dataset_stream((PAYLOAD,), replace(manifest(), window_start_utc=END))

    def test_unknown_schema_is_rejected(self):
        with self.assertRaises(ValueError):
            verify_dataset_stream((PAYLOAD,), replace(manifest(), schema_version=2))

    def test_malformed_digest_is_rejected(self):
        with self.assertRaises(ValueError):
            verify_dataset_stream((PAYLOAD,), replace(manifest(), data_sha256="not-a-hash"))

    def test_missing_rights_reference_is_rejected(self):
        with self.assertRaises(ValueError):
            verify_dataset_stream((PAYLOAD,), replace(manifest(), source_rights_evidence_id=" "))

    def test_manifest_ids_are_validated(self):
        with self.assertRaises(ValueError):
            verify_dataset_stream((PAYLOAD,), replace(manifest(), source_provider_id="Bad Provider"))


if __name__ == "__main__":
    unittest.main()
