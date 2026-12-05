from __future__ import annotations

import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from markets.research.early_discovery import (
    CandidatePolicy,
    CandidateSnapshot,
    EvidenceTrustDecision,
    assess_candidate,
    canonical_evidence_sha256,
    USDC_MINT,
)

NOW = datetime(2026, 12, 4, 10, 0, tzinfo=timezone.utc)


def policy():
    return CandidatePolicy(
        max_observation_age_seconds=300,
        min_liquidity_usd=Decimal("10000"),
        min_volume_5m_usd=Decimal("1000"),
        max_spread_bps=Decimal("100"),
        max_price_impact_bps=Decimal("150"),
        min_exit_capacity_usd=Decimal("5000"),
        max_top10_holder_pct=Decimal("50"),
        max_deployer_holder_pct=Decimal("10"),
        min_unique_buyers_5m=10,
        min_buy_sell_imbalance=Decimal("0.10"),
    )


def snapshot():
    return CandidateSnapshot(
        chain="solana",
        token_mint="4vJ9JU1bJJE96FWSJKvHsmmFADCg4gpZQff4P3bkLKi",
        pool_address="8qbHbw2BbbTHBW1sbeqakYXVKRQM8Ne7pLK7m6CVfeR",
        dex="raydium",
        base_mint="4vJ9JU1bJJE96FWSJKvHsmmFADCg4gpZQff4P3bkLKi",
        quote_mint=USDC_MINT,
        provider="fixture-provider",
        endpoint="https://fixture.invalid/market",
        parser_version="fixture-parser-v1",
        raw_response_sha256="a" * 64,
        provider_attestation_id="fixture-attestation-1",
        source_rights_evidence_id="fixture-rights-1",
        pool_created_at_utc=NOW - timedelta(minutes=10),
        first_seen_at_utc=NOW - timedelta(minutes=4),
        provider_observed_at_utc=NOW - timedelta(seconds=30),
        captured_at_utc=NOW - timedelta(seconds=20),
        price_usd=Decimal("0.01"),
        circulating_supply=Decimal("1000000"),
        fdv_usd=Decimal("50000"),
        liquidity_usd=Decimal("25000"),
        volume_5m_usd=Decimal("5000"),
        unique_buyers_5m=25,
        unique_sellers_5m=12,
        buy_volume_5m_usd=Decimal("3500"),
        sell_volume_5m_usd=Decimal("1500"),
        spread_bps=Decimal("40"),
        price_impact_bps=Decimal("60"),
        exit_capacity_usd=Decimal("8000"),
        top10_holder_pct=Decimal("35"),
        deployer_holder_pct=Decimal("2"),
        mint_authority_disabled=True,
        freeze_authority_disabled=True,
        upgrade_authority_disabled=True,
        lp_lock_verified=True,
    )


def trusted_decision(item):
    return EvidenceTrustDecision(
        True, True, True, canonical_evidence_sha256(item)
    )


class EarlyDiscoveryTests(unittest.TestCase):
    def assess(self, item=None, pol=None):
        return assess_candidate(
            item or snapshot(),
            pol or policy(),
            now_utc=NOW,
            trust_verifier=trusted_decision,
        )

    def test_complete_verified_evidence_is_research_ready_but_never_paper_eligible(self):
        result = self.assess()
        self.assertEqual(result.status, "RESEARCH_READY")
        self.assertTrue(result.research_ready)
        self.assertFalse(result.paper_eligible)
        self.assertEqual(result.market_cap_usd, Decimal("10000"))
        self.assertEqual(result.fdv_usd, Decimal("50000"))

    def test_fdv_is_never_substituted_for_unknown_market_cap(self):
        item = replace(snapshot(), circulating_supply=None, fdv_usd=Decimal("9000000"))
        result = self.assess(item)
        self.assertIsNone(result.market_cap_usd)
        self.assertEqual(result.status, "INSUFFICIENT_EVIDENCE")
        self.assertIn("MARKET_CAP_UNKNOWN", result.reason_codes)

    def test_missing_trusted_verifier_blocks_even_complete_snapshot(self):
        result = assess_candidate(snapshot(), policy(), now_utc=NOW)
        self.assertEqual(result.status, "BLOCKED")
        self.assertIn("TRUST_VERIFIER_MISSING", result.reason_codes)

    def test_unverified_provider_blocks_even_when_metrics_pass(self):
        result = assess_candidate(
            snapshot(), policy(), now_utc=NOW,
            trust_verifier=lambda item: EvidenceTrustDecision(False, True, True, canonical_evidence_sha256(item)),
        )
        self.assertEqual(result.status, "BLOCKED")
        self.assertIn("PROVIDER_ATTESTATION_UNVERIFIED", result.reason_codes)

    def test_attestation_digest_must_bind_the_exact_candidate_snapshot(self):
        original = snapshot()
        trusted_for_original = trusted_decision(original)
        changed = replace(original, liquidity_usd=Decimal("26000"))
        result = assess_candidate(
            changed, policy(), now_utc=NOW,
            trust_verifier=lambda _: trusted_for_original,
        )
        self.assertEqual(result.status, "BLOCKED")
        self.assertIn("ATTESTATION_EVIDENCE_BINDING_MISMATCH", result.reason_codes)

    def test_canonical_evidence_digest_is_deterministic_and_64_hex(self):
        first = canonical_evidence_sha256(snapshot())
        second = canonical_evidence_sha256(snapshot())
        self.assertEqual(first, second)
        self.assertEqual(len(first), 64)
        self.assertRegex(first, r"^[0-9a-f]{64}$")

    def test_unverified_rights_and_no_retention_permission_block(self):
        result = assess_candidate(
            snapshot(), policy(), now_utc=NOW,
            trust_verifier=lambda item: EvidenceTrustDecision(True, False, False, canonical_evidence_sha256(item)),
        )
        self.assertEqual(result.status, "BLOCKED")
        self.assertIn("SOURCE_RIGHTS_UNVERIFIED", result.reason_codes)
        self.assertIn("DATA_RETENTION_NOT_PERMITTED", result.reason_codes)

    def test_mint_substitution_is_rejected(self):
        result = self.assess(replace(snapshot(), base_mint="8qbHbw2BbbTHBW1sbeqakYXVKRQM8Ne7pLK7m6CVfeR"))
        self.assertEqual(result.status, "REJECTED")
        self.assertIn("BASE_MINT_MISMATCH", result.reason_codes)

    def test_invalid_token_mint_encoding_is_blocked(self):
        result = self.assess(replace(snapshot(), token_mint="TokenMint111111111111111111111111111111111"))
        self.assertEqual(result.status, "BLOCKED")
        self.assertIn("INVALID_TOKEN_MINT", result.reason_codes)

    def test_invalid_pool_address_encoding_is_blocked(self):
        result = self.assess(replace(snapshot(), pool_address="PoolAddress111111111111111111111111111111"))
        self.assertEqual(result.status, "BLOCKED")
        self.assertIn("INVALID_POOL_ADDRESS", result.reason_codes)

    def test_invalid_base_mint_encoding_is_blocked(self):
        result = self.assess(replace(snapshot(), base_mint="InvalidMint"))
        self.assertEqual(result.status, "BLOCKED")
        self.assertIn("INVALID_BASE_MINT", result.reason_codes)

    def test_noncanonical_quote_mint_is_rejected(self):
        result = self.assess(replace(snapshot(), quote_mint="CktRuQ2mttgRGkXJtyksdKHjUdc2C4TgDzyB98oEzy8"))
        self.assertEqual(result.status, "REJECTED")
        self.assertIn("UNSUPPORTED_QUOTE_MINT", result.reason_codes)

    def test_missing_pool_creation_time_remains_insufficient(self):
        result = self.assess(replace(snapshot(), pool_created_at_utc=None))
        self.assertEqual(result.status, "INSUFFICIENT_EVIDENCE")
        self.assertIn("MISSING_POOL_CREATED_AT_UTC", result.reason_codes)

    def test_stale_observation_is_insufficient_not_zero_filled(self):
        item = replace(snapshot(), captured_at_utc=NOW - timedelta(minutes=10))
        result = self.assess(item)
        self.assertEqual(result.status, "INSUFFICIENT_EVIDENCE")
        self.assertIn("STALE_SNAPSHOT", result.reason_codes)

    def test_missing_capture_and_holder_evidence_stays_unknown(self):
        item = replace(
            snapshot(),
            captured_at_utc=None,
            top10_holder_pct=None,
            deployer_holder_pct=None,
        )
        result = self.assess(item)
        self.assertEqual(result.status, "INSUFFICIENT_EVIDENCE")
        self.assertIn("MISSING_CAPTURED_AT_UTC", result.reason_codes)
        self.assertIn("MISSING_TOP10_HOLDER_SHARE", result.reason_codes)
        self.assertIn("MISSING_DEPLOYER_SHARE", result.reason_codes)

    def test_high_holder_concentration_is_rejected(self):
        result = self.assess(replace(snapshot(), top10_holder_pct=Decimal("75")))
        self.assertEqual(result.status, "REJECTED")
        self.assertIn("TOP10_CONCENTRATION_FAILED", result.reason_codes)

    def test_active_mint_authority_is_rejected(self):
        result = self.assess(replace(snapshot(), mint_authority_disabled=False))
        self.assertEqual(result.status, "REJECTED")
        self.assertIn("MINT_AUTHORITY_ENABLED", result.reason_codes)

    def test_insufficient_buy_sell_imbalance_is_rejected(self):
        item = replace(
            snapshot(),
            buy_volume_5m_usd=Decimal("1000"),
            sell_volume_5m_usd=Decimal("4000"),
        )
        result = self.assess(item)
        self.assertEqual(result.status, "REJECTED")
        self.assertIn("BUY_SELL_IMBALANCE_FAILED", result.reason_codes)

    def test_missing_exit_capacity_is_not_assumed_safe(self):
        result = self.assess(replace(snapshot(), exit_capacity_usd=None))
        self.assertEqual(result.status, "INSUFFICIENT_EVIDENCE")
        self.assertIn("MISSING_EXIT_CAPACITY", result.reason_codes)

    def test_exit_capacity_below_explicit_policy_floor_is_rejected(self):
        result = self.assess(replace(snapshot(), exit_capacity_usd=Decimal("1000")))
        self.assertEqual(result.status, "REJECTED")
        self.assertIn("MIN_EXIT_CAPACITY_FAILED", result.reason_codes)

    def test_exit_capacity_cannot_exceed_reported_pool_liquidity(self):
        result = self.assess(replace(snapshot(), exit_capacity_usd=Decimal("30000")))
        self.assertEqual(result.status, "REJECTED")
        self.assertIn("EXIT_CAPACITY_EXCEEDS_LIQUIDITY", result.reason_codes)

    def test_buy_and_sell_volumes_must_reconcile_to_total_volume(self):
        item = replace(snapshot(), volume_5m_usd=Decimal("1000"))
        result = self.assess(item)
        self.assertEqual(result.status, "REJECTED")
        self.assertIn("BUY_SELL_VOLUME_EXCEEDS_TOTAL", result.reason_codes)

    def test_provider_observation_cannot_precede_pool_creation(self):
        item = replace(
            snapshot(),
            pool_created_at_utc=NOW - timedelta(seconds=10),
            provider_observed_at_utc=NOW - timedelta(seconds=30),
        )
        result = self.assess(item)
        self.assertEqual(result.status, "INSUFFICIENT_EVIDENCE")
        self.assertIn("PROVIDER_OBSERVATION_BEFORE_POOL_CREATION", result.reason_codes)

    def test_future_capture_time_is_insufficient(self):
        item = replace(snapshot(), captured_at_utc=NOW + timedelta(seconds=1))
        result = self.assess(item)
        self.assertEqual(result.status, "INSUFFICIENT_EVIDENCE")
        self.assertIn("FUTURE_CAPTURE_TIME", result.reason_codes)

    def test_naive_timestamp_is_rejected_as_invalid_input(self):
        item = replace(snapshot(), captured_at_utc=datetime(2026, 12, 4, 9, 59))
        with self.assertRaises(ValueError):
            self.assess(item)

    def test_boolean_is_not_accepted_as_numeric(self):
        item = replace(snapshot(), liquidity_usd=True)
        with self.assertRaises(ValueError):
            self.assess(item)

    def test_non_finite_decimal_is_rejected(self):
        item = replace(snapshot(), price_usd=Decimal("NaN"))
        with self.assertRaises(ValueError):
            self.assess(item)

    def test_unsupported_chain_is_rejected(self):
        result = self.assess(replace(snapshot(), chain="ethereum"))
        self.assertEqual(result.status, "REJECTED")
        self.assertIn("UNSUPPORTED_CHAIN", result.reason_codes)

    def test_policy_must_be_explicit_and_valid(self):
        invalid = replace(policy(), max_top10_holder_pct=Decimal("101"))
        with self.assertRaises(ValueError):
            self.assess(pol=invalid)


if __name__ == "__main__":
    unittest.main()
