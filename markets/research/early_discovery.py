"""Offline, fail-closed evidence contract for early Solana meme discovery.

This module performs no network access, persistence, trading, or PAPER execution.
It evaluates caller-supplied snapshots only. A research-ready result is never
PAPER_ELIGIBLE and cannot bypass the independent M6 risk engine.
"""
from __future__ import annotations

from dataclasses import dataclass, fields
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Callable, Optional
import hashlib
import json
import re

SOL_MINT = "So11111111111111111111111111111111111111112"
USDC_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
SUPPORTED_QUOTE_MINTS = frozenset({SOL_MINT, USDC_MINT})
SUPPORTED_DEXES = frozenset({"raydium", "orca"})
_BASE58_ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
_BASE58_INDEX = {character: index for index, character in enumerate(_BASE58_ALPHABET)}


def _is_solana_pubkey(value: object) -> bool:
    """Return True only for a base58 address decoding to exactly 32 bytes."""
    if not isinstance(value, str) or not value:
        return False
    number = 0
    for character in value:
        digit = _BASE58_INDEX.get(character)
        if digit is None:
            return False
        number = number * 58 + digit
    leading_zero_bytes = len(value) - len(value.lstrip("1"))
    decoded_length = leading_zero_bytes + ((number.bit_length() + 7) // 8)
    return decoded_length == 32


def canonical_evidence_sha256(snapshot: "CandidateSnapshot") -> str:
    """Hash the exact normalized snapshot fields for verifier/attestation binding.

    This digest is not a signature and does not establish trust. The injected
    verifier must authenticate this digest with an independently pinned key and
    separately validate provider rights and retention permission.
    """
    if not isinstance(snapshot, CandidateSnapshot):
        raise TypeError("snapshot must be CandidateSnapshot")
    payload = {}
    for item in fields(snapshot):
        value = getattr(snapshot, item.name)
        if isinstance(value, Decimal):
            payload[item.name] = str(value)
        elif isinstance(value, datetime):
            if value.tzinfo is None or value.utcoffset() is None:
                raise ValueError(f"{item.name} must be timezone-aware for attestation binding")
            payload[item.name] = value.astimezone(timezone.utc).isoformat(timespec="microseconds")
        else:
            payload[item.name] = value
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


@dataclass(frozen=True)
class CandidateSnapshot:
    """Point-in-time evidence. Missing values remain None, never implicit zero."""

    chain: str
    token_mint: str
    pool_address: str
    dex: str
    base_mint: str
    quote_mint: str
    provider: str
    endpoint: str
    parser_version: str
    raw_response_sha256: str
    provider_attestation_id: str
    source_rights_evidence_id: str
    pool_created_at_utc: Optional[datetime]
    first_seen_at_utc: Optional[datetime]
    provider_observed_at_utc: Optional[datetime]
    captured_at_utc: Optional[datetime]
    price_usd: Optional[Decimal] = None
    circulating_supply: Optional[Decimal] = None
    fdv_usd: Optional[Decimal] = None
    liquidity_usd: Optional[Decimal] = None
    volume_5m_usd: Optional[Decimal] = None
    unique_buyers_5m: Optional[int] = None
    unique_sellers_5m: Optional[int] = None
    buy_volume_5m_usd: Optional[Decimal] = None
    sell_volume_5m_usd: Optional[Decimal] = None
    spread_bps: Optional[Decimal] = None
    price_impact_bps: Optional[Decimal] = None
    exit_capacity_usd: Optional[Decimal] = None
    top10_holder_pct: Optional[Decimal] = None
    deployer_holder_pct: Optional[Decimal] = None
    mint_authority_disabled: Optional[bool] = None
    freeze_authority_disabled: Optional[bool] = None
    upgrade_authority_disabled: Optional[bool] = None
    lp_lock_verified: Optional[bool] = None

    @property
    def market_cap_usd(self) -> Optional[Decimal]:
        """Circulating market cap only; FDV is never used as a substitute."""
        price = _decimal(self.price_usd, "price_usd")
        supply = _decimal(self.circulating_supply, "circulating_supply")
        if price is None or supply is None:
            return None
        return price * supply


@dataclass(frozen=True)
class EvidenceTrustDecision:
    """Result returned only by the trusted composition-root verifier."""

    provider_attested: bool
    rights_verified: bool
    retention_allowed: bool
    attested_evidence_sha256: Optional[str] = None


@dataclass(frozen=True)
class CandidatePolicy:
    """Explicit research thresholds; no hidden or inferred default thresholds."""

    max_observation_age_seconds: int
    min_liquidity_usd: Decimal
    min_volume_5m_usd: Decimal
    max_spread_bps: Decimal
    max_price_impact_bps: Decimal
    min_exit_capacity_usd: Decimal
    max_top10_holder_pct: Decimal
    max_deployer_holder_pct: Decimal
    min_unique_buyers_5m: int
    min_buy_sell_imbalance: Decimal


@dataclass(frozen=True)
class CandidateAssessment:
    status: str
    reason_codes: tuple[str, ...]
    market_cap_usd: Optional[Decimal]
    fdv_usd: Optional[Decimal]
    research_ready: bool
    paper_eligible: bool = False


def _decimal(value, field: str) -> Optional[Decimal]:
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError(f"{field} must not be boolean")
    try:
        result = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be a finite decimal") from exc
    if not result.is_finite():
        raise ValueError(f"{field} must be a finite decimal")
    return result


def _aware_utc(value: Optional[datetime], field: str) -> Optional[datetime]:
    if value is None:
        return None
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)


def _validate_policy(policy: CandidatePolicy) -> None:
    if isinstance(policy.max_observation_age_seconds, bool) or not isinstance(
        policy.max_observation_age_seconds, int
    ) or policy.max_observation_age_seconds < 0:
        raise ValueError("max_observation_age_seconds must be a nonnegative integer")
    if isinstance(policy.min_unique_buyers_5m, bool) or not isinstance(
        policy.min_unique_buyers_5m, int
    ) or policy.min_unique_buyers_5m < 0:
        raise ValueError("min_unique_buyers_5m must be a nonnegative integer")
    decimal_fields = (
        "min_liquidity_usd", "min_volume_5m_usd", "max_spread_bps",
        "max_price_impact_bps", "min_exit_capacity_usd", "max_top10_holder_pct",
        "max_deployer_holder_pct", "min_buy_sell_imbalance",
    )
    for name in decimal_fields:
        value = _decimal(getattr(policy, name), name)
        if value is None:
            raise ValueError(f"{name} is required")
        if name in {"max_top10_holder_pct", "max_deployer_holder_pct"} and not 0 <= value <= 100:
            raise ValueError(f"{name} must be between 0 and 100")
        if name == "min_buy_sell_imbalance" and not -1 <= value <= 1:
            raise ValueError(f"{name} must be between -1 and 1")
        if name not in {"min_buy_sell_imbalance"} and value < 0:
            raise ValueError(f"{name} must be nonnegative")


def assess_candidate(
    snapshot: CandidateSnapshot,
    policy: CandidatePolicy,
    *,
    now_utc: datetime,
    trust_verifier: Optional[Callable[[CandidateSnapshot], EvidenceTrustDecision]] = None,
) -> CandidateAssessment:
    """Assess supplied evidence without network, storage, orders, or M6 authority."""
    _validate_policy(policy)
    now = _aware_utc(now_utc, "now_utc")
    if now is None:
        raise ValueError("now_utc is required")
    if not isinstance(snapshot, CandidateSnapshot):
        raise TypeError("snapshot must be CandidateSnapshot")

    reasons: set[str] = set()
    blocked = False
    insufficient = False

    # Exact identity checks: symbols are deliberately not part of identity.
    for name in ("chain", "token_mint", "pool_address", "dex", "base_mint", "quote_mint", "provider", "endpoint"):
        value = getattr(snapshot, name)
        if not isinstance(value, str) or not value.strip():
            reasons.add(f"MISSING_{name.upper()}")
            insufficient = True
    if snapshot.chain != "solana":
        reasons.add("UNSUPPORTED_CHAIN")
    if snapshot.dex not in SUPPORTED_DEXES:
        reasons.add("UNSUPPORTED_DEX")
    if snapshot.base_mint != snapshot.token_mint:
        reasons.add("BASE_MINT_MISMATCH")
    # Solana public keys must be canonical base58 encodings of exactly 32 bytes.
    for name in ("token_mint", "base_mint", "pool_address", "quote_mint"):
        value = getattr(snapshot, name)
        if isinstance(value, str) and value and not _is_solana_pubkey(value):
            reasons.add(f"INVALID_{name.upper()}")
            blocked = True
    if snapshot.quote_mint not in SUPPORTED_QUOTE_MINTS:
        reasons.add("UNSUPPORTED_QUOTE_MINT")

    # These identifiers bind the record to auditable source and parser evidence.
    for name in ("parser_version", "provider_attestation_id", "source_rights_evidence_id"):
        value = getattr(snapshot, name)
        if not isinstance(value, str) or not value.strip():
            reasons.add(f"MISSING_{name.upper()}")
            insufficient = True
    raw_hash = snapshot.raw_response_sha256
    if not isinstance(raw_hash, str) or re.fullmatch(r"[0-9a-f]{64}", raw_hash) is None:
        reasons.add("INVALID_RAW_RESPONSE_SHA256")
        blocked = True

    # Bind the verifier decision to the exact immutable snapshot. The digest
    # does not authenticate itself; the injected verifier must verify a signature
    # against an independently pinned provider trust anchor.
    evidence_digest = canonical_evidence_sha256(snapshot)
    if trust_verifier is None:
        reasons.add("TRUST_VERIFIER_MISSING")
        blocked = True
    else:
        try:
            trust = trust_verifier(snapshot)
        except Exception:
            trust = None
        if not isinstance(trust, EvidenceTrustDecision):
            reasons.add("TRUST_VERIFICATION_FAILED")
            blocked = True
        else:
            if trust.attested_evidence_sha256 != evidence_digest:
                reasons.add("ATTESTATION_EVIDENCE_BINDING_MISMATCH")
                blocked = True
            if trust.provider_attested is not True:
                reasons.add("PROVIDER_ATTESTATION_UNVERIFIED")
                blocked = True
            if trust.rights_verified is not True:
                reasons.add("SOURCE_RIGHTS_UNVERIFIED")
                blocked = True
            if trust.retention_allowed is not True:
                reasons.add("DATA_RETENTION_NOT_PERMITTED")
                blocked = True

    first_seen = _aware_utc(snapshot.first_seen_at_utc, "first_seen_at_utc")
    observed = _aware_utc(snapshot.provider_observed_at_utc, "provider_observed_at_utc")
    captured = _aware_utc(snapshot.captured_at_utc, "captured_at_utc")
    pool_created = _aware_utc(snapshot.pool_created_at_utc, "pool_created_at_utc")
    for name, value in (
        ("pool_created_at_utc", pool_created),
        ("first_seen_at_utc", first_seen),
        ("provider_observed_at_utc", observed),
        ("captured_at_utc", captured),
    ):
        if value is None:
            reasons.add(f"MISSING_{name.upper()}")
            insufficient = True
    if pool_created and pool_created > now:
        reasons.add("FUTURE_POOL_CREATED_TIME")
        insufficient = True
    if pool_created and observed and observed < pool_created:
        reasons.add("PROVIDER_OBSERVATION_BEFORE_POOL_CREATION")
        insufficient = True
    if first_seen and first_seen > now:
        reasons.add("FUTURE_FIRST_SEEN_TIME")
        insufficient = True
    if observed and observed > now:
        reasons.add("FUTURE_PROVIDER_OBSERVATION")
        insufficient = True
    if captured and captured > now:
        reasons.add("FUTURE_CAPTURE_TIME")
        insufficient = True
    if pool_created and first_seen and pool_created > first_seen:
        reasons.add("POOL_CREATED_AFTER_FIRST_SEEN")
        insufficient = True
    if first_seen and captured and first_seen > captured:
        reasons.add("FIRST_SEEN_AFTER_CAPTURE")
        insufficient = True
    if observed and captured and observed > captured:
        reasons.add("PROVIDER_TIME_AFTER_CAPTURE")
        insufficient = True
    if captured and 0 <= (now - captured).total_seconds() > policy.max_observation_age_seconds:
        reasons.add("STALE_SNAPSHOT")
        insufficient = True

    numeric_fields = (
        "price_usd", "circulating_supply", "fdv_usd", "liquidity_usd",
        "volume_5m_usd", "buy_volume_5m_usd", "sell_volume_5m_usd",
        "spread_bps", "price_impact_bps", "exit_capacity_usd",
        "top10_holder_pct", "deployer_holder_pct",
    )
    numeric = {}
    for name in numeric_fields:
        value = _decimal(getattr(snapshot, name), name)
        numeric[name] = value
        if value is not None and value < 0:
            raise ValueError(f"{name} must be nonnegative")
    for name in ("price_usd", "circulating_supply"):
        if numeric[name] == 0:
            raise ValueError(f"{name} must be positive when supplied")
    for name in ("top10_holder_pct", "deployer_holder_pct"):
        if numeric[name] is not None and numeric[name] > 100:
            raise ValueError(f"{name} must not exceed 100")

    market_cap = None
    if numeric["price_usd"] is not None and numeric["circulating_supply"] is not None:
        market_cap = numeric["price_usd"] * numeric["circulating_supply"]
    else:
        reasons.add("MARKET_CAP_UNKNOWN")
        insufficient = True

    threshold_fields = (
        ("liquidity_usd", "MISSING_LIQUIDITY", policy.min_liquidity_usd, "MIN_LIQUIDITY_FAILED"),
        ("volume_5m_usd", "MISSING_VOLUME_5M", policy.min_volume_5m_usd, "MIN_VOLUME_5M_FAILED"),
    )
    for field, missing_code, minimum, failure_code in threshold_fields:
        value = numeric[field]
        if value is None:
            reasons.add(missing_code)
            insufficient = True
        elif value < _decimal(minimum, "policy threshold"):
            reasons.add(failure_code)

    bounded_fields = (
        ("spread_bps", "MISSING_SPREAD", policy.max_spread_bps, "MAX_SPREAD_FAILED"),
        ("price_impact_bps", "MISSING_PRICE_IMPACT", policy.max_price_impact_bps, "MAX_PRICE_IMPACT_FAILED"),
        ("exit_capacity_usd", "MISSING_EXIT_CAPACITY", policy.min_exit_capacity_usd, "MIN_EXIT_CAPACITY_FAILED"),
    )
    for field, missing_code, maximum, failure_code in bounded_fields:
        value = numeric[field]
        if value is None:
            reasons.add(missing_code)
            insufficient = True
        elif field == "exit_capacity_usd":
            if value < _decimal(maximum, "policy threshold"):
                reasons.add(failure_code)
        elif value > _decimal(maximum, "policy threshold"):
            reasons.add(failure_code)

    integer_fields = ("unique_buyers_5m", "unique_sellers_5m")
    for field in integer_fields:
        value = getattr(snapshot, field)
        if value is None:
            reasons.add(f"MISSING_{field.upper()}")
            insufficient = True
        elif isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(f"{field} must be a nonnegative integer")
    buyers = snapshot.unique_buyers_5m
    if buyers is not None and isinstance(buyers, int) and not isinstance(buyers, bool):
        if buyers < policy.min_unique_buyers_5m:
            reasons.add("MIN_UNIQUE_BUYERS_FAILED")

    buy_volume = numeric["buy_volume_5m_usd"]
    sell_volume = numeric["sell_volume_5m_usd"]
    if buy_volume is None or sell_volume is None:
        reasons.add("MISSING_BUY_SELL_VOLUME")
        insufficient = True
    elif numeric["volume_5m_usd"] is not None and buy_volume + sell_volume > numeric["volume_5m_usd"]:
        reasons.add("BUY_SELL_VOLUME_EXCEEDS_TOTAL")
    elif buy_volume + sell_volume == 0:
        reasons.add("BUY_SELL_FLOW_UNKNOWN")
        insufficient = True
    else:
        imbalance = (buy_volume - sell_volume) / (buy_volume + sell_volume)
        if imbalance < _decimal(policy.min_buy_sell_imbalance, "min_buy_sell_imbalance"):
            reasons.add("BUY_SELL_IMBALANCE_FAILED")

    concentration_fields = (
        ("top10_holder_pct", policy.max_top10_holder_pct, "MISSING_TOP10_HOLDER_SHARE", "TOP10_CONCENTRATION_FAILED"),
        ("deployer_holder_pct", policy.max_deployer_holder_pct, "MISSING_DEPLOYER_SHARE", "DEPLOYER_CONCENTRATION_FAILED"),
    )
    for field, maximum, missing_code, failure_code in concentration_fields:
        value = numeric[field]
        if value is None:
            reasons.add(missing_code)
            insufficient = True
        elif value > _decimal(maximum, "concentration threshold"):
            reasons.add(failure_code)

    boolean_fields = (
        ("mint_authority_disabled", "MINT_AUTHORITY_UNKNOWN", "MINT_AUTHORITY_ENABLED"),
        ("freeze_authority_disabled", "FREEZE_AUTHORITY_UNKNOWN", "FREEZE_AUTHORITY_ENABLED"),
        ("upgrade_authority_disabled", "UPGRADE_AUTHORITY_UNKNOWN", "UPGRADE_AUTHORITY_ENABLED"),
        ("lp_lock_verified", "LP_LOCK_UNKNOWN", "LP_LOCK_NOT_VERIFIED"),
    )
    for field, unknown_code, failure_code in boolean_fields:
        value = getattr(snapshot, field)
        if value is None:
            reasons.add(unknown_code)
            insufficient = True
        elif value is not True:
            reasons.add(failure_code)

    if numeric["exit_capacity_usd"] is not None and numeric["liquidity_usd"] is not None:
        if numeric["exit_capacity_usd"] > numeric["liquidity_usd"]:
            reasons.add("EXIT_CAPACITY_EXCEEDS_LIQUIDITY")

    if blocked:
        status = "BLOCKED"
    elif insufficient:
        status = "INSUFFICIENT_EVIDENCE"
    elif reasons:
        status = "REJECTED"
    else:
        status = "RESEARCH_READY"

    return CandidateAssessment(
        status=status,
        reason_codes=tuple(sorted(reasons)),
        market_cap_usd=market_cap,
        fdv_usd=numeric["fdv_usd"],
        research_ready=status == "RESEARCH_READY",
        paper_eligible=False,
    )
