import base64
import hashlib
import json
import tempfile
from unittest import mock
import subprocess
import unittest
from pathlib import Path

import market_order_status_evidence as status_evidence
from market_order_status_evidence import (
    FROZEN_END_TIMESTAMP,
    FROZEN_START_TIMESTAMP,
    FROZEN_SYMBOLS,
    MarketOrderStatusEvidenceError,
    evidence_payload_sha256,
    load_verified_market_order_status_timeline,
    verify_market_order_status_timeline,
    _review_attestation_message,
)
from market_order_availability import build_market_order_availability_mask


STEP = 3600


def _capture_bytes(source):
    payload = {
        "capture_schema_version": 1,
        "capture_kind": "SYNTHETIC_STATUS_TIMELINE_TEST_FIXTURE",
        "source_id": source["source_id"],
        "evidence_type": source["evidence_type"],
        "source_url": source["url"],
        "claim": source["claim"],
    }
    return json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")


def _interval(start, end, *, trading="Enabled", matching="Enabled",
              market_orders="Enabled",
              status_semantics_version="BITSTAMP_MARKETS_API_V2_PRE_2026_11_09_EXPLICIT"):
    legacy_state_evidence = None
    if status_semantics_version == "BITSTAMP_MARKETS_API_V2_PRE_2026_11_09_EXPLICIT":
        legacy_state_evidence = {
            "trading_source_ids": ["legacy-order-entry"],
            "matching_source_ids": ["legacy-matching"],
            "instant_and_market_orders_source_ids": ["legacy-market-orders"],
        }
    return {
        "start_timestamp": start,
        "end_timestamp": end,
        "market_type": "SPOT",
        "trading": trading,
        "matching": matching,
        "instant_and_market_orders": market_orders,
        "source_ids": ["status-ledger"],
        "status_semantics_version": status_semantics_version,
        "semantics_source_ids": ["market-state-semantics"],
        "legacy_state_evidence": legacy_state_evidence,
    }


def _noncanonical_b64_same_bytes(encoded):
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
    padding = len(encoded) - len(encoded.rstrip("="))
    position = -2 if padding == 1 else -3 if padding == 2 else None
    if position is None:
        raise AssertionError("fixture expected padded Base64")
    value = alphabet.index(encoded[position])
    keep = 0b111100 if padding == 1 else 0b110000
    replacement = (value & keep) | 1
    candidate = encoded[:position] + alphabet[replacement] + (
        encoded[position + 1:] if position != -1 else ""
    )
    if base64.b64decode(candidate, validate=True) != base64.b64decode(encoded, validate=True):
        raise AssertionError("noncanonical Base64 fixture changed decoded bytes")
    return candidate


def valid_manifest():
    sources = [
        {
            "source_id": "listing",
            "evidence_type": "LISTING_NOTICE",
            "url": "https://blog.bitstamp.net/synthetic-listing",
            "published_date": "2024-01-01",
            "claim": "Synthetic official listing evidence for unit tests.",
            "snapshot_path": "evidence/source_captures/listing.json",
            "snapshot_sha256": "0" * 64,
        },
        {
            "source_id": "status-ledger",
            "evidence_type": "MARKET_STATUS_LEDGER",
            "url": "https://status.bitstamp.net/synthetic-status-ledger",
            "published_date": "2026-11-01",
            "claim": "Synthetic complete per-market status ledger for unit tests.",
            "snapshot_path": "evidence/source_captures/status-ledger.json",
            "snapshot_sha256": "0" * 64,
        },
        {
            "source_id": "rights",
            "evidence_type": "DATA_RIGHTS",
            "url": "https://www.bitstamp.net/synthetic-rights-clarification",
            "published_date": "2026-11-01",
            "claim": "Synthetic written personal noncommercial rights clarification fixture.",
            "snapshot_path": "evidence/source_captures/rights.json",
            "snapshot_sha256": "0" * 64,
        },
        {
            "source_id": "market-state-semantics",
            "evidence_type": "MARKET_STATE_SEMANTICS",
            "url": "https://www.bitstamp.net/api/",
            "published_date": "2026-11-09",
            "claim": "Official 2026-11-09 API changelog defines trading as order entry and adds a separate matching field; the entire UTC change date is treated as ambiguous for historical reconstruction.",
            "snapshot_path": "evidence/source_captures/market-state-semantics.json",
            "snapshot_sha256": "0" * 64,
        },
        {
            "source_id": "legacy-order-entry",
            "evidence_type": "LEGACY_ORDER_ENTRY_STATE",
            "url": "https://status.bitstamp.net/synthetic-legacy-order-entry",
            "published_date": "2026-11-01",
            "claim": "Synthetic independent evidence explicitly establishing legacy historical order-entry state.",
            "snapshot_path": "evidence/source_captures/legacy-order-entry.json",
            "snapshot_sha256": "0" * 64,
        },
        {
            "source_id": "legacy-matching",
            "evidence_type": "LEGACY_MATCHING_STATE",
            "url": "https://status.bitstamp.net/synthetic-legacy-matching",
            "published_date": "2026-11-01",
            "claim": "Synthetic independent evidence explicitly establishing legacy historical matching state.",
            "snapshot_path": "evidence/source_captures/legacy-matching.json",
            "snapshot_sha256": "0" * 64,
        },
        {
            "source_id": "legacy-market-orders",
            "evidence_type": "LEGACY_MARKET_ORDER_STATE",
            "url": "https://status.bitstamp.net/synthetic-legacy-market-orders",
            "published_date": "2026-11-01",
            "claim": "Synthetic independent evidence explicitly establishing legacy historical instant and market order availability.",
            "snapshot_path": "evidence/source_captures/legacy-market-orders.json",
            "snapshot_sha256": "0" * 64,
        },
    ]
    markets = []
    for symbol in FROZEN_SYMBOLS:
        eligible = FROZEN_START_TIMESTAMP
        if symbol == "pepeusd":
            eligible += 100 * STEP
        order_enable = eligible - 1
        listing = eligible - 100 * STEP
        matching = eligible - 90 * STEP
        intervals = [
            _interval(eligible, eligible + 10 * STEP),
            _interval(
                eligible + 10 * STEP, FROZEN_END_TIMESTAMP,
                matching="Disabled", market_orders="Disabled",
            ),
        ]
        markets.append({
            "market_symbol": symbol,
            "pair": {
                "btcusd": "BTC/USD",
                "ethusd": "ETH/USD",
                "xrpusd": "XRP/USD",
                "dogeusd": "DOGE/USD",
                "shibusd": "SHIB/USD",
                "pepeusd": "PEPE/USD",
                "solusd": "SOL/USD",
            }[symbol],
            "market_type": "SPOT",
            "global_scope": "GLOBAL_PUBLIC_MARKET",
            "first_listing_timestamp": listing,
            "first_matching_enabled_timestamp": matching,
            "first_market_orders_enabled_timestamp": order_enable,
            "eligible_start_timestamp": eligible,
            "coverage_end_timestamp": FROZEN_END_TIMESTAMP,
            "listing_source_ids": ["listing"],
            "first_matching_source_ids": ["legacy-matching"],
            "market_order_source_ids": ["legacy-market-orders"],
            "status_intervals": intervals,
        })
    manifest = {
        "schema_version": 1,
        "preregistration_id": "BITSTAMP_PERSONAL_SPOT_STATUS_TIMELINE_V1_2026-11-29",
        "candidate_symbols": list(FROZEN_SYMBOLS),
        "requested_window": {
            "start_timestamp": FROZEN_START_TIMESTAMP,
            "end_timestamp": FROZEN_END_TIMESTAMP,
            "interval_seconds": STEP,
        },
        "date_policy": {
            "status": "APPROVED",
            "mode": "PER_MARKET_INCEPTION_GLOBAL_UTC_OOS_V1",
        },
        "data_rights": {
            "status": "APPROVED_PERSONAL_NONCOMMERCIAL",
            "scope": "PERSONAL_NONCOMMERCIAL_SPOT_RESEARCH",
            "source_ids": ["rights"],
        },
        "independent_review": {"status": "NOT_YET_SET", "reviewers": []},
        "source_evidence": sources,
        "markets": markets,
    }
    return manifest


def verify_fixture(
    manifest, *, update_review=True, corrupt_source_id=None,
    omit_source_id=None, expected_override=None,
    capture_claim_mismatch_source_id=None,
    capture_schema_boolean_source_id=None,
    capture_evidence_type_mismatch_source_id=None,
    tamper_signature_for=None, omit_signature_for=None,
    omit_registry_reviewer=None, same_key_for_second=False,
    expected_registry_override=None, apply_registry_test_pin=True,
    apply_status_test_pin=True, noncanonical_registry=False,
    openssl_unavailable=False, noncanonical_signature_for=None,
    noncanonical_public_key_for=None,
):
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        for source in manifest["source_evidence"]:
            path = source.get("snapshot_path")
            if (
                isinstance(path, str)
                and path.startswith("evidence/source_captures/")
                and not path.startswith("/")
                and "\\" not in path
                and all(part not in {"", ".", ".."} for part in path.split("/"))
            ):
                target = root.joinpath(*path.split("/"))
                if source["source_id"] != omit_source_id:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    capture = _capture_bytes(source)
                    if (
                        source["source_id"] == capture_claim_mismatch_source_id
                        or source["source_id"] == capture_schema_boolean_source_id
                        or source["source_id"] == capture_evidence_type_mismatch_source_id
                    ):
                        capture_payload = json.loads(capture.decode("utf-8"))
                        if source["source_id"] == capture_claim_mismatch_source_id:
                            capture_payload["claim"] = "Different claim from manifest"
                        if source["source_id"] == capture_schema_boolean_source_id:
                            capture_payload["capture_schema_version"] = True
                        if source["source_id"] == capture_evidence_type_mismatch_source_id:
                            capture_payload["evidence_type"] = "LEGACY_MATCHING_STATE"
                        capture = json.dumps(
                            capture_payload, sort_keys=True, separators=(",", ":"),
                            ensure_ascii=False,
                        ).encode("utf-8")
                    payload = capture + b"tampered" if source["source_id"] == corrupt_source_id else capture
                    target.write_bytes(payload)
                    if (
                        source.get("snapshot_sha256") == "0" * 64
                        or source["source_id"] == capture_claim_mismatch_source_id
                        or source["source_id"] == capture_schema_boolean_source_id
                    ):
                        source["snapshot_sha256"] = hashlib.sha256(capture).hexdigest()
        digest = evidence_payload_sha256(manifest)
        if update_review:
            review = manifest.get("independent_review")
            if not isinstance(review, dict):
                review = {"status": "NOT_YET_SET", "reviewers": []}
            reviewers = review.get("reviewers")
            if not isinstance(reviewers, list) or not reviewers:
                reviewers = [
                    {
                        "reviewer_id": reviewer_id,
                        "status": "ACCEPTED",
                        "reviewed_evidence_sha256": digest,
                        "reviewed_market_identity": True,
                        "reviewed_order_enable_times": True,
                        "reviewed_interval_coverage": True,
                        "reviewed_disabled_intervals": True,
                        "reviewed_status_semantics": True,
                        "reviewed_data_rights": True,
                    }
                    for reviewer_id in ("reviewer-alpha", "reviewer-beta")
                ]
            review["status"] = "ACCEPTED"
            review["reviewers"] = reviewers
            for reviewer in reviewers:
                reviewer["reviewed_evidence_sha256"] = digest
            manifest["independent_review"] = review
        reviewers = manifest["independent_review"]["reviewers"]

        registry_reviewers = []
        private_keys = {}
        for index, reviewer in enumerate(reviewers):
            reviewer_id = reviewer["reviewer_id"]
            if reviewer_id in private_keys:
                private_key = private_keys[reviewer_id]
            elif same_key_for_second and index == 1:
                private_key = private_keys[reviewers[0]["reviewer_id"]]
                private_keys[reviewer_id] = private_key
            else:
                private_key = root / f"{reviewer_id}-{index}.private.pem"
                subprocess.run(
                    ["openssl", "genpkey", "-algorithm", "ED25519",
                     "-out", str(private_key)],
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE, check=True, timeout=5,
                )
                private_keys[reviewer_id] = private_key
            public_der_path = root / f"{reviewer_id}-{index}.public.der"
            subprocess.run(
                ["openssl", "pkey", "-in", str(private_key), "-pubout",
                 "-outform", "DER", "-out", str(public_der_path)],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE, check=True, timeout=5,
            )
            public_der = public_der_path.read_bytes()
            if reviewer_id not in {row["reviewer_id"] for row in registry_reviewers}:
                encoded_public_der = base64.b64encode(public_der).decode("ascii")
                if reviewer_id == noncanonical_public_key_for:
                    encoded_public_der = _noncanonical_b64_same_bytes(encoded_public_der)
                registry_reviewers.append({
                    "reviewer_id": reviewer_id,
                    "status": "ACTIVE",
                    "public_key_ed25519_der_b64": encoded_public_der,
                })
            message_path = root / f"{reviewer_id}-{index}.message.bin"
            signature_path = root / f"{reviewer_id}-{index}.signature.bin"
            message_path.write_bytes(_review_attestation_message(digest, reviewer))
            subprocess.run(
                ["openssl", "pkeyutl", "-sign", "-inkey", str(private_key),
                 "-rawin", "-in", str(message_path), "-out", str(signature_path)],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE, check=True, timeout=5,
            )
            signature = signature_path.read_bytes()
            if reviewer_id == tamper_signature_for:
                signature = bytes([signature[0] ^ 1]) + signature[1:]
            encoded_signature = base64.b64encode(signature).decode("ascii")
            if reviewer_id == noncanonical_signature_for:
                encoded_signature = _noncanonical_b64_same_bytes(encoded_signature)
            reviewer["signature_ed25519_b64"] = encoded_signature
            if reviewer_id == omit_signature_for:
                reviewer.pop("signature_ed25519_b64")

        if len(registry_reviewers) < 2:
            unused_private = root / "unused-trust-reviewer.private.pem"
            unused_public = root / "unused-trust-reviewer.public.der"
            subprocess.run(
                ["openssl", "genpkey", "-algorithm", "ED25519", "-out", str(unused_private)],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE, check=True, timeout=5,
            )
            subprocess.run(
                ["openssl", "pkey", "-in", str(unused_private), "-pubout",
                 "-outform", "DER", "-out", str(unused_public)],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE, check=True, timeout=5,
            )
            registry_reviewers.append({
                "reviewer_id": "unused-trust-reviewer",
                "status": "ACTIVE",
                "public_key_ed25519_der_b64": base64.b64encode(
                    unused_public.read_bytes()
                ).decode("ascii"),
            })

        registry = {
            "schema_version": 1,
            "registry_id": "BITSTAMP_SPOT_REVIEWER_TRUST_ROOT_V1",
            "reviewers": [
                ({**row, "reviewer_id": "reviewer-gamma"}
                 if row["reviewer_id"] == omit_registry_reviewer else row)
                for row in registry_reviewers
            ],
        }
        registry_raw = json.dumps(
            registry,
            sort_keys=not noncanonical_registry,
            separators=(",", ":"),
            ensure_ascii=False,
        ).encode("utf-8")
        registry_digest = hashlib.sha256(registry_raw).hexdigest()
        raw = json.dumps(
            manifest, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode("utf-8")
        expected = digest if expected_override is None else expected_override
        expected_registry = (
            registry_digest if expected_registry_override is None
            else expected_registry_override
        )
        with mock.patch.object(
            status_evidence,
            "EXPECTED_STATUS_TIMELINE_SHA256",
            expected if apply_status_test_pin else None,
        ):
            with mock.patch.object(
                status_evidence,
                "EXPECTED_REVIEWER_REGISTRY_SHA256",
                expected_registry if apply_registry_test_pin else None,
            ):
                if openssl_unavailable:
                    with mock.patch.object(status_evidence.shutil, "which", return_value=None):
                        return verify_market_order_status_timeline(
                            raw,
                            snapshot_root=root,
                            trusted_reviewer_registry_raw=registry_raw,
                        )
                return verify_market_order_status_timeline(
                    raw,
                    snapshot_root=root,
                    trusted_reviewer_registry_raw=registry_raw,
                )


class MarketOrderStatusEvidenceTests(unittest.TestCase):
    def test_accepts_all_seven_markets_and_explicit_disabled_intervals(self):
        result = verify_fixture(valid_manifest())
        self.assertEqual(result["market_count"], 7)
        self.assertTrue(result["rights_verified"])
        self.assertTrue(result["independent_review_accepted"])
        self.assertEqual(len(result["reviewer_registry_sha256"]), 64)
        self.assertEqual(
            {reviewer["reviewer_id"] for reviewer in result["verified_reviewers"]},
            {"reviewer-alpha", "reviewer-beta"},
        )
        self.assertTrue(all(
            len(reviewer["public_key_sha256"]) == 64
            for reviewer in result["verified_reviewers"]
        ))
        self.assertGreater(
            result["eligible_start_by_symbol"]["pepeusd"],
            FROZEN_START_TIMESTAMP,
        )
        shib = result["status_intervals_by_symbol"]["shibusd"]
        self.assertEqual(shib[1]["matching"], "Disabled")
        self.assertEqual(shib[1]["instant_and_market_orders"], "Disabled")
        first_interval = shib[0]
        self.assertEqual(
            first_interval["status_semantics_version"],
            "BITSTAMP_MARKETS_API_V2_PRE_2026_11_09_EXPLICIT",
        )
        self.assertEqual(
            set(first_interval["legacy_state_evidence"]),
            {
                "trading_source_ids",
                "matching_source_ids",
                "instant_and_market_orders_source_ids",
            },
        )

    def test_legacy_no_matching_state_keeps_order_entry_distinct_from_matching(self):
        manifest = valid_manifest()
        interval_row = manifest["markets"][0]["status_intervals"][1]
        interval_row["trading"] = "Enabled"
        interval_row["matching"] = "Disabled"
        interval_row["instant_and_market_orders"] = "Disabled"
        result = verify_fixture(manifest)
        no_matching_interval = result["status_intervals_by_symbol"]["btcusd"][1]
        self.assertEqual(no_matching_interval["trading"], "Enabled")
        self.assertEqual(no_matching_interval["matching"], "Disabled")
        self.assertEqual(no_matching_interval["instant_and_market_orders"], "Disabled")
        self.assertEqual(
            no_matching_interval["status_semantics_version"],
            "BITSTAMP_MARKETS_API_V2_PRE_2026_11_09_EXPLICIT",
        )

    def test_legacy_status_requires_separate_explicit_evidence_for_each_state(self):
        manifest = valid_manifest()
        interval_row = manifest["markets"][0]["status_intervals"][0]
        interval_row["legacy_state_evidence"]["matching_source_ids"] = ["legacy-order-entry"]
        with self.assertRaisesRegex(MarketOrderStatusEvidenceError, "not LEGACY_MATCHING_STATE"):
            verify_fixture(manifest)

    def test_legacy_status_without_matching_evidence_cannot_be_reconstructed(self):
        manifest = valid_manifest()
        interval_row = manifest["markets"][0]["status_intervals"][0]
        interval_row["legacy_state_evidence"] = None
        with self.assertRaisesRegex(MarketOrderStatusEvidenceError, "separate explicit evidence"):
            verify_fixture(manifest)

    def test_legacy_status_interval_cannot_cross_ambiguous_change_date(self):
        manifest = valid_manifest()
        interval_row = manifest["markets"][0]["status_intervals"][0]
        interval_row["end_timestamp"] = 1794182401
        manifest["markets"][0]["status_intervals"][1]["start_timestamp"] = 1794182401
        with self.assertRaisesRegex(MarketOrderStatusEvidenceError, "ambiguous 2026-11-09"):
            verify_fixture(manifest)

    def test_current_status_semantics_are_not_applied_before_november_10_utc(self):
        manifest = valid_manifest()
        interval_row = manifest["markets"][0]["status_intervals"][0]
        interval_row["status_semantics_version"] = "BITSTAMP_MARKETS_API_V2_POST_2026_11_09"
        interval_row["legacy_state_evidence"] = None
        with self.assertRaisesRegex(MarketOrderStatusEvidenceError, "cannot be applied before"):
            verify_fixture(manifest)

    def test_semantics_version_requires_official_bitstamp_changelog_source(self):
        manifest = valid_manifest()
        interval_row = manifest["markets"][0]["status_intervals"][0]
        interval_row["semantics_source_ids"] = ["status-ledger"]
        with self.assertRaisesRegex(MarketOrderStatusEvidenceError, "not MARKET_STATE_SEMANTICS"):
            verify_fixture(manifest)

    def test_each_reviewer_must_attest_status_semantics_interpretation(self):
        manifest = valid_manifest()
        verify_fixture(manifest)
        manifest["independent_review"]["reviewers"][0]["reviewed_status_semantics"] = False
        with self.assertRaisesRegex(MarketOrderStatusEvidenceError, "reviewed_status_semantics"):
            verify_fixture(manifest)

    def test_verified_timeline_can_feed_the_market_order_mask(self):
        result = verify_fixture(valid_manifest())
        start = result["eligible_start_by_symbol"]["shibusd"]
        candles = [
            {
                "open_timestamp": start + index * STEP,
                "timestamp": start + (index + 1) * STEP,
                "open": "100", "high": "101", "low": "99",
                "close": "100", "volume": "1000",
            }
            for index in range(11)
        ]
        mask = build_market_order_availability_mask(
            candles,
            result["status_intervals_by_symbol"]["shibusd"],
            market_symbol="shibusd",
            pair="SHIB/USD",
            status_timeline_sha256=result["status_timeline_sha256"],
        )
        self.assertEqual(mask["execution_allowed_at_open"][:10], [True] * 10)
        self.assertEqual(mask["execution_allowed_at_open"][10], False)

    def test_digest_must_be_explicitly_pinned(self):
        manifest = valid_manifest()
        with self.assertRaisesRegex(MarketOrderStatusEvidenceError, "digest does not match"):
            verify_fixture(manifest, expected_override="0" * 64)

    def test_unapproved_rights_fail_closed(self):
        manifest = valid_manifest()
        manifest["data_rights"]["status"] = "NOT_VERIFIED"
        with self.assertRaisesRegex(MarketOrderStatusEvidenceError, "rights are not explicitly accepted"):
            verify_fixture(manifest)

    def test_two_distinct_reviewers_must_attest_same_digest(self):
        manifest = valid_manifest()
        result = verify_fixture(manifest)
        self.assertEqual(result["market_count"], 7)
        manifest["independent_review"]["reviewers"][1]["reviewer_id"] = "reviewer-alpha"
        with self.assertRaisesRegex(MarketOrderStatusEvidenceError, "must be distinct"):
            verify_fixture(manifest)

    def test_tampered_ed25519_review_signature_is_rejected(self):
        with self.assertRaisesRegex(MarketOrderStatusEvidenceError, "signature is invalid"):
            verify_fixture(valid_manifest(), tamper_signature_for="reviewer-alpha")

    def test_reviewer_signature_is_mandatory(self):
        with self.assertRaisesRegex(MarketOrderStatusEvidenceError, "reviewers\\[0\\] schema"):
            verify_fixture(valid_manifest(), omit_signature_for="reviewer-alpha")

    def test_reviewer_must_exist_in_independently_pinned_registry(self):
        with self.assertRaisesRegex(MarketOrderStatusEvidenceError, "not in the independently pinned trust registry"):
            verify_fixture(valid_manifest(), omit_registry_reviewer="reviewer-beta")

    def test_default_loader_fails_closed_while_reviewer_registry_pin_is_unset(self):
        self.assertIsNone(status_evidence.EXPECTED_REVIEWER_REGISTRY_SHA256)
        with tempfile.TemporaryDirectory() as temp:
            manifest_path = Path(temp) / "MARKET_ORDER_STATUS_TIMELINE_V1.json"
            manifest_path.write_bytes(b"{}")
            with self.assertRaisesRegex(MarketOrderStatusEvidenceError, "registry digest is not pinned"):
                load_verified_market_order_status_timeline(manifest_path)

    def test_production_loader_requires_status_digest_even_when_reviewer_registry_is_pinned(self):
        self.assertIsNone(status_evidence.EXPECTED_STATUS_TIMELINE_SHA256)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            manifest_path = root / "MARKET_ORDER_STATUS_TIMELINE_V1.json"
            registry_path = root / "TRUSTED_REVIEWERS_V1.json"
            manifest_path.write_bytes(b"{}")
            registry_raw = b"{}"
            registry_path.write_bytes(registry_raw)
            with mock.patch.object(
                status_evidence,
                "EXPECTED_REVIEWER_REGISTRY_SHA256",
                hashlib.sha256(registry_raw).hexdigest(),
            ):
                with self.assertRaisesRegex(MarketOrderStatusEvidenceError, "accepted status timeline digest is not pinned"):
                    load_verified_market_order_status_timeline(
                        manifest_path, registry_path
                    )

    def test_caller_cannot_choose_its_own_status_timeline_trust_pin(self):
        with self.assertRaisesRegex(MarketOrderStatusEvidenceError, "digest is not pinned"):
            verify_fixture(valid_manifest(), apply_status_test_pin=False)

    def test_caller_cannot_choose_its_own_reviewer_registry_trust_pin(self):
        with self.assertRaisesRegex(MarketOrderStatusEvidenceError, "registry digest is not pinned"):
            verify_fixture(valid_manifest(), apply_registry_test_pin=False)

    def test_trusted_reviewer_registry_digest_must_match_its_independent_pin(self):
        with self.assertRaisesRegex(MarketOrderStatusEvidenceError, "registry SHA-256 does not match"):
            verify_fixture(valid_manifest(), expected_registry_override="0" * 64)

    def test_reviewer_verification_fails_closed_without_openssl(self):
        with self.assertRaisesRegex(MarketOrderStatusEvidenceError, "OpenSSL is required"):
            verify_fixture(valid_manifest(), openssl_unavailable=True)

    def test_trusted_reviewer_registry_must_use_canonical_json(self):
        with self.assertRaisesRegex(MarketOrderStatusEvidenceError, "canonical JSON"):
            verify_fixture(valid_manifest(), noncanonical_registry=True)

    def test_noncanonical_public_key_base64_is_rejected(self):
        with self.assertRaisesRegex(MarketOrderStatusEvidenceError, "public key base64 is not canonical"):
            verify_fixture(
                valid_manifest(),
                noncanonical_public_key_for="reviewer-alpha",
            )

    def test_noncanonical_signature_base64_is_rejected(self):
        with self.assertRaisesRegex(MarketOrderStatusEvidenceError, "signature base64 is not canonical"):
            verify_fixture(
                valid_manifest(),
                noncanonical_signature_for="reviewer-alpha",
            )

    def test_two_reviewer_ids_cannot_share_one_public_key(self):
        with self.assertRaisesRegex(MarketOrderStatusEvidenceError, "duplicate Ed25519 public keys"):
            verify_fixture(valid_manifest(), same_key_for_second=True)

    def test_every_reviewer_must_attest_disabled_interval_review(self):
        manifest = valid_manifest()
        verify_fixture(manifest)
        manifest["independent_review"]["reviewers"][0]["reviewed_disabled_intervals"] = False
        with self.assertRaisesRegex(MarketOrderStatusEvidenceError, "reviewed_disabled_intervals"):
            verify_fixture(manifest)

    def test_oversized_capture_is_rejected_with_bounded_read(self):
        manifest = valid_manifest()
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for source in manifest["source_evidence"]:
                target = root / source["snapshot_path"]
                target.parent.mkdir(parents=True, exist_ok=True)
                payload = _capture_bytes(source)
                if source["source_id"] == "status-ledger":
                    payload = b"x" * (64 * 1024 + 1)
                target.write_bytes(payload)
                source["snapshot_sha256"] = hashlib.sha256(payload).hexdigest()
            digest = evidence_payload_sha256(manifest)
            reviewers = [{
                "reviewer_id": reviewer_id, "status": "ACCEPTED",
                "reviewed_evidence_sha256": digest,
                "reviewed_market_identity": True,
                "reviewed_order_enable_times": True,
                "reviewed_interval_coverage": True,
                "reviewed_disabled_intervals": True,
                "reviewed_status_semantics": True,
                "reviewed_data_rights": True,
            } for reviewer_id in ("reviewer-alpha", "reviewer-beta")]
            manifest["independent_review"] = {"status": "ACCEPTED", "reviewers": reviewers}
            raw = json.dumps(manifest, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
            with mock.patch.object(
                status_evidence,
                "EXPECTED_STATUS_TIMELINE_SHA256",
                digest,
            ):
                with mock.patch.object(
                    status_evidence,
                    "EXPECTED_REVIEWER_REGISTRY_SHA256",
                    hashlib.sha256(b"{}").hexdigest(),
                ):
                    with self.assertRaisesRegex(MarketOrderStatusEvidenceError, "capture must be 1 byte to 64 KiB"):
                        verify_market_order_status_timeline(
                            raw,
                            snapshot_root=root,
                            trusted_reviewer_registry_raw=b"{}",
                        )

    def test_tampered_or_missing_source_capture_fails(self):
        manifest = valid_manifest()
        with self.assertRaisesRegex(MarketOrderStatusEvidenceError, "capture SHA-256 does not match"):
            verify_fixture(manifest, corrupt_source_id="status-ledger")
        manifest = valid_manifest()
        with self.assertRaisesRegex(MarketOrderStatusEvidenceError, "missing or unreadable"):
            verify_fixture(manifest, omit_source_id="status-ledger")

    def test_path_traversal_is_rejected(self):
        manifest = valid_manifest()
        manifest["source_evidence"][0]["snapshot_path"] = "../../outside.json"
        with self.assertRaisesRegex(MarketOrderStatusEvidenceError, "must stay beneath"):
            verify_fixture(manifest)

    def test_market_pair_identity_and_exact_universe_are_checked(self):
        manifest = valid_manifest()
        manifest["markets"][0]["pair"] = "ETH/USD"
        with self.assertRaisesRegex(MarketOrderStatusEvidenceError, "pair identity"):
            verify_fixture(manifest)
        manifest = valid_manifest()
        manifest["candidate_symbols"].pop()
        with self.assertRaisesRegex(MarketOrderStatusEvidenceError, "candidate universe"):
            verify_fixture(manifest)

    def test_invalid_calendar_date_is_rejected_even_when_iso_shape_matches(self):
        manifest = valid_manifest()
        manifest["source_evidence"][1]["published_date"] = "2026-13-41"
        with self.assertRaisesRegex(MarketOrderStatusEvidenceError, "not a real calendar date"):
            verify_fixture(manifest)

    def test_boolean_capture_schema_version_cannot_equal_integer_one(self):
        with self.assertRaisesRegex(MarketOrderStatusEvidenceError, "capture identity does not match"):
            verify_fixture(
                valid_manifest(),
                capture_schema_boolean_source_id="status-ledger",
            )

    def test_source_capture_evidence_type_must_match_manifest(self):
        with self.assertRaisesRegex(MarketOrderStatusEvidenceError, "capture identity does not match"):
            verify_fixture(
                valid_manifest(),
                capture_evidence_type_mismatch_source_id="status-ledger",
            )

    def test_capture_claim_must_match_the_manifest_record(self):
        with self.assertRaisesRegex(MarketOrderStatusEvidenceError, "capture identity does not match"):
            verify_fixture(
                valid_manifest(),
                capture_claim_mismatch_source_id="status-ledger",
            )

    def test_unreasonably_large_unix_timestamps_are_rejected(self):
        manifest = valid_manifest()
        manifest["markets"][0]["first_listing_timestamp"] = 253402300800
        with self.assertRaisesRegex(MarketOrderStatusEvidenceError, "supported Unix timestamp"):
            verify_fixture(manifest)

    def test_first_matching_timestamp_requires_matching_specific_evidence_type(self):
        manifest = valid_manifest()
        manifest["markets"][0]["first_matching_source_ids"] = ["legacy-order-entry"]
        with self.assertRaisesRegex(MarketOrderStatusEvidenceError, "not LEGACY_MATCHING_STATE"):
            verify_fixture(manifest)

    def test_first_market_order_timestamp_requires_market_order_specific_evidence_type(self):
        manifest = valid_manifest()
        manifest["markets"][0]["market_order_source_ids"] = ["legacy-matching"]
        with self.assertRaisesRegex(MarketOrderStatusEvidenceError, "not LEGACY_MARKET_ORDER_STATE"):
            verify_fixture(manifest)

    def test_market_order_enable_time_must_map_to_eligible_hour(self):
        manifest = valid_manifest()
        manifest["markets"][0]["eligible_start_timestamp"] += STEP
        with self.assertRaisesRegex(MarketOrderStatusEvidenceError, "does not follow the full"):
            verify_fixture(manifest)

    def test_timeline_must_be_contiguous_and_reach_frozen_end(self):
        manifest = valid_manifest()
        manifest["markets"][0]["status_intervals"][1]["start_timestamp"] += STEP
        with self.assertRaisesRegex(MarketOrderStatusEvidenceError, "gap, overlap"):
            verify_fixture(manifest)
        manifest = valid_manifest()
        manifest["markets"][0]["status_intervals"][-1]["end_timestamp"] -= STEP
        with self.assertRaisesRegex(MarketOrderStatusEvidenceError, "does not reach"):
            verify_fixture(manifest)

    def test_unknown_or_contradictory_market_order_state_fails(self):
        manifest = valid_manifest()
        manifest["markets"][0]["status_intervals"][1]["matching"] = "Unknown"
        with self.assertRaisesRegex(MarketOrderStatusEvidenceError, "unknown matching"):
            verify_fixture(manifest)
        manifest = valid_manifest()
        manifest["markets"][0]["status_intervals"][0]["matching"] = "Disabled"
        with self.assertRaisesRegex(MarketOrderStatusEvidenceError, "enables market orders while"):
            verify_fixture(manifest)

    def test_status_intervals_must_reference_official_market_status_ledger(self):
        manifest = valid_manifest()
        manifest["markets"][0]["status_intervals"][0]["source_ids"] = ["listing"]
        with self.assertRaisesRegex(MarketOrderStatusEvidenceError, "not MARKET_STATUS_LEDGER"):
            verify_fixture(manifest)

    def test_malformed_url_port_fails_as_a_controlled_evidence_error(self):
        manifest = valid_manifest()
        manifest["source_evidence"][1]["url"] = "https://status.bitstamp.net:bad/status"
        with self.assertRaisesRegex(MarketOrderStatusEvidenceError, "URL is malformed"):
            verify_fixture(manifest)

    def test_listing_and_rights_sources_must_have_the_right_evidence_types(self):
        manifest = valid_manifest()
        manifest["markets"][0]["listing_source_ids"] = ["status-ledger"]
        with self.assertRaisesRegex(MarketOrderStatusEvidenceError, "not LISTING_NOTICE"):
            verify_fixture(manifest)
        manifest = valid_manifest()
        manifest["data_rights"]["source_ids"] = ["listing"]
        with self.assertRaisesRegex(MarketOrderStatusEvidenceError, "not DATA_RIGHTS"):
            verify_fixture(manifest)


if __name__ == "__main__":
    unittest.main()
