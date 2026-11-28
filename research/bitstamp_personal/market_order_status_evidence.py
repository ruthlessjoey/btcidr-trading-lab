"""Fail-closed verifier for future versioned Bitstamp SPOT status timelines.

This is separate from the frozen V2 point-in-time gate. It accepts explicit
Enabled and Disabled intervals only when the entire per-market candle window
is covered by hash-pinned official-source extracts, rights are approved, and
two independent reviewers attest to the same evidence digest. It performs no
network access and does not enable data retrieval or trading.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from datetime import date
from typing import Any
from urllib.parse import urlsplit

MAX_EVIDENCE_BYTES = 512 * 1024
MAX_CAPTURE_BYTES = 64 * 1024
MAX_UNIX_TIMESTAMP = 253402300799
EXPECTED_STATUS_TIMELINE_SHA256: str | None = None
EVIDENCE_FILENAME = "MARKET_ORDER_STATUS_TIMELINE_V1.json"

PREREGISTRATION_ID = "BITSTAMP_PERSONAL_SPOT_STATUS_TIMELINE_V1_2026-11-29"
FROZEN_SYMBOLS = (
    "btcusd", "ethusd", "xrpusd", "dogeusd", "shibusd", "pepeusd", "solusd"
)
PAIR_BY_SYMBOL = {
    "btcusd": "BTC/USD",
    "ethusd": "ETH/USD",
    "xrpusd": "XRP/USD",
    "dogeusd": "DOGE/USD",
    "shibusd": "SHIB/USD",
    "pepeusd": "PEPE/USD",
    "solusd": "SOL/USD",
}
FROZEN_START_TIMESTAMP = 1704067200
FROZEN_END_TIMESTAMP = 1793491200
INTERVAL_SECONDS = 3600
OFFICIAL_HOSTS_BY_TYPE = {
    "LISTING_NOTICE": frozenset({"blog.bitstamp.net"}),
    "MARKET_STATUS_LEDGER": frozenset({"status.bitstamp.net", "www.bitstamp.net"}),
    "DATA_RIGHTS": frozenset({"www.bitstamp.net"}),
}
_HASH = re.compile(r"^[0-9a-f]{64}$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class MarketOrderStatusEvidenceError(ValueError):
    """Status timeline evidence is incomplete, untrusted, or internally inconsistent."""


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise MarketOrderStatusEvidenceError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _reject_constant(value):
    raise MarketOrderStatusEvidenceError(
        f"non-standard JSON constant is forbidden: {value}"
    )


def _canonical_bytes(value: object) -> bytes:
    try:
        return json.dumps(
            value, sort_keys=True, separators=(",", ":"),
            ensure_ascii=False, allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError, RecursionError) as exc:
        raise MarketOrderStatusEvidenceError(
            "status timeline is not canonical JSON data"
        ) from exc


def evidence_payload_sha256(manifest: dict[str, Any]) -> str:
    """Hash all evidence facts and intervals, excluding reviewer attestations."""
    payload = {
        key: value for key, value in manifest.items()
        if key != "independent_review"
    }
    return hashlib.sha256(_canonical_bytes(payload)).hexdigest()


def _timestamp(value: object, field: str) -> int:
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or value < 0
        or value > MAX_UNIX_TIMESTAMP
    ):
        raise MarketOrderStatusEvidenceError(
            f"{field} must be a supported Unix timestamp between 0 and year 9999"
        )
    return value


def _bounded_string(value: object, field: str, maximum: int = 512) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise MarketOrderStatusEvidenceError(
            f"{field} must be a bounded non-empty string"
        )
    return value


def _sha(value: object, field: str) -> str:
    if not isinstance(value, str) or _HASH.fullmatch(value) is None:
        raise MarketOrderStatusEvidenceError(
            f"{field} must be lowercase SHA-256"
        )
    return value


def _ceil_hour(timestamp: int) -> int:
    return (
        (timestamp + INTERVAL_SECONDS - 1) // INTERVAL_SECONDS
    ) * INTERVAL_SECONDS


def _verify_capture_file(
    source: dict[str, Any],
    *,
    snapshot_root: Path | None,
) -> None:
    source_id = source["source_id"]
    relative = source["snapshot_path"]
    digest = source["snapshot_sha256"]
    _sha(digest, f"{source_id}.snapshot_sha256")
    if (
        not isinstance(relative, str)
        or not relative
        or "\\" in relative
        or relative.startswith("/")
    ):
        raise MarketOrderStatusEvidenceError(
            f"source {source_id} snapshot path is invalid"
        )
    parts = relative.split("/")
    if (
        parts[:2] != ["evidence", "source_captures"]
        or any(part in {"", ".", ".."} for part in parts)
    ):
        raise MarketOrderStatusEvidenceError(
            f"source {source_id} snapshot path must stay beneath evidence/source_captures"
        )
    if snapshot_root is None:
        raise MarketOrderStatusEvidenceError(
            "snapshot root is required for offline evidence verification"
        )

    root = Path(snapshot_root).resolve()
    candidate = root.joinpath(*parts)
    current = root
    for part in parts:
        current = current / part
        if current.is_symlink():
            raise MarketOrderStatusEvidenceError(
                f"source {source_id} snapshot path contains a symbolic link"
            )
    try:
        resolved = candidate.resolve(strict=True)
        if not resolved.is_relative_to(root) or not resolved.is_file():
            raise MarketOrderStatusEvidenceError(
                f"source {source_id} capture escapes the evidence root"
            )
        with resolved.open("rb") as handle:
            raw = handle.read(MAX_CAPTURE_BYTES + 1)
    except MarketOrderStatusEvidenceError:
        raise
    except OSError as exc:
        raise MarketOrderStatusEvidenceError(
            f"source {source_id} capture is missing or unreadable"
        ) from exc
    if not raw or len(raw) > MAX_CAPTURE_BYTES:
        raise MarketOrderStatusEvidenceError(
            f"source {source_id} capture must be 1 byte to 64 KiB"
        )
    if hashlib.sha256(raw).hexdigest() != digest:
        raise MarketOrderStatusEvidenceError(
            f"source {source_id} capture SHA-256 does not match"
        )
    try:
        capture = json.loads(
            raw.decode("utf-8", errors="strict"),
            object_pairs_hook=_unique_object,
            parse_constant=_reject_constant,
        )
    except MarketOrderStatusEvidenceError:
        raise
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        raise MarketOrderStatusEvidenceError(
            f"source {source_id} capture is not strict UTF-8 JSON"
        ) from exc
    if not isinstance(capture, dict):
        raise MarketOrderStatusEvidenceError(
            f"source {source_id} capture must be a JSON object"
        )
    if (
        type(capture.get("capture_schema_version")) is not int
        or capture.get("capture_schema_version") != 1
        or not isinstance(capture.get("capture_kind"), str)
        or not capture.get("capture_kind").strip()
        or capture.get("source_id") != source_id
        or capture.get("source_url") != source["url"]
        or capture.get("claim") != source["claim"]
    ):
        raise MarketOrderStatusEvidenceError(
            f"source {source_id} capture identity does not match the manifest"
        )


def _source_index(
    sources: object,
    *,
    snapshot_root: Path | None,
) -> dict[str, dict[str, Any]]:
    if not isinstance(sources, list) or not sources:
        raise MarketOrderStatusEvidenceError(
            "source_evidence must be a non-empty list"
        )
    result: dict[str, dict[str, Any]] = {}
    for index, source in enumerate(sources):
        expected_fields = {
            "source_id", "evidence_type", "url", "published_date",
            "claim", "snapshot_path", "snapshot_sha256",
        }
        if not isinstance(source, dict) or set(source) != expected_fields:
            raise MarketOrderStatusEvidenceError(
                f"source_evidence[{index}] schema is invalid"
            )
        source_id = _bounded_string(
            source["source_id"], f"source_evidence[{index}].source_id", 128
        )
        if source_id in result:
            raise MarketOrderStatusEvidenceError(
                "source_id values must be unique"
            )
        evidence_type = source["evidence_type"]
        if not isinstance(evidence_type, str) or evidence_type not in OFFICIAL_HOSTS_BY_TYPE:
            raise MarketOrderStatusEvidenceError(
                f"source_evidence[{index}].evidence_type is invalid"
            )
        url = _bounded_string(
            source["url"], f"source_evidence[{index}].url", 2048
        )
        try:
            parsed = urlsplit(url)
            port = parsed.port
        except ValueError as exc:
            raise MarketOrderStatusEvidenceError(
                f"source {source_id} URL is malformed"
            ) from exc
        if (
            parsed.scheme != "https"
            or parsed.hostname not in OFFICIAL_HOSTS_BY_TYPE[evidence_type]
            or parsed.username is not None
            or parsed.password is not None
            or port is not None
            or parsed.query
            or parsed.fragment
        ):
            raise MarketOrderStatusEvidenceError(
                f"source {source_id} URL is not an allowed official HTTPS source for {evidence_type}"
            )
        published = source["published_date"]
        if published is not None:
            if not isinstance(published, str) or _DATE.fullmatch(published) is None:
                raise MarketOrderStatusEvidenceError(
                    f"source {source_id} published_date must be YYYY-MM-DD or null"
                )
            try:
                date.fromisoformat(published)
            except ValueError as exc:
                raise MarketOrderStatusEvidenceError(
                    f"source {source_id} published_date is not a real calendar date"
                ) from exc
        _bounded_string(source["claim"], f"source {source_id}.claim", 2048)
        _verify_capture_file(source, snapshot_root=snapshot_root)
        result[source_id] = source
    return result


def _referenced_sources(
    ids: object,
    source_index: dict[str, dict[str, Any]],
    field: str,
    required_type: str,
) -> None:
    if not isinstance(ids, list) or not ids:
        raise MarketOrderStatusEvidenceError(
            f"{field} must reference at least one source"
        )
    if any(not isinstance(source_id, str) for source_id in ids):
        raise MarketOrderStatusEvidenceError(
            f"{field} source IDs must be strings"
        )
    if len(set(ids)) != len(ids):
        raise MarketOrderStatusEvidenceError(
            f"{field} contains duplicate source IDs"
        )
    for source_id in ids:
        source = source_index.get(source_id)
        if source is None:
            raise MarketOrderStatusEvidenceError(
                f"{field} references an unknown source"
            )
        if source["evidence_type"] != required_type:
            raise MarketOrderStatusEvidenceError(
                f"{field} source {source_id} is not {required_type} evidence"
            )


def _verify_review(review: object, digest: str) -> None:
    if not isinstance(review, dict) or set(review) != {"status", "reviewers"}:
        raise MarketOrderStatusEvidenceError(
            "independent_review schema is invalid"
        )
    if review["status"] != "ACCEPTED":
        raise MarketOrderStatusEvidenceError(
            "independent status timeline review is not accepted"
        )
    reviewers = review["reviewers"]
    if not isinstance(reviewers, list) or len(reviewers) < 2:
        raise MarketOrderStatusEvidenceError(
            "at least two independent reviewers are required"
        )
    seen = set()
    required = {
        "reviewer_id", "status", "reviewed_evidence_sha256",
        "reviewed_market_identity", "reviewed_order_enable_times",
        "reviewed_interval_coverage", "reviewed_disabled_intervals",
        "reviewed_data_rights",
    }
    for index, reviewer in enumerate(reviewers):
        if not isinstance(reviewer, dict) or set(reviewer) != required:
            raise MarketOrderStatusEvidenceError(
                f"independent_review.reviewers[{index}] schema is invalid"
            )
        reviewer_id = _bounded_string(
            reviewer["reviewer_id"], f"reviewer[{index}].reviewer_id", 128
        )
        if reviewer_id in seen:
            raise MarketOrderStatusEvidenceError(
                "independent reviewers must be distinct"
            )
        seen.add(reviewer_id)
        if reviewer["status"] != "ACCEPTED":
            raise MarketOrderStatusEvidenceError(
                f"reviewer[{index}] has not accepted the timeline"
            )
        if reviewer["reviewed_evidence_sha256"] != digest:
            raise MarketOrderStatusEvidenceError(
                f"reviewer[{index}] reviewed a different evidence digest"
            )
        for flag in (
            "reviewed_market_identity", "reviewed_order_enable_times",
            "reviewed_interval_coverage", "reviewed_disabled_intervals",
            "reviewed_data_rights",
        ):
            if reviewer[flag] is not True:
                raise MarketOrderStatusEvidenceError(
                    f"reviewer[{index}] did not attest {flag}"
                )


def _verify_market(
    market: object,
    index: int,
    sources: dict[str, dict[str, Any]],
    requested_end: int,
) -> tuple[str, int, list[dict[str, Any]]]:
    fields = {
        "market_symbol", "pair", "market_type", "global_scope",
        "first_listing_timestamp", "first_matching_enabled_timestamp",
        "first_market_orders_enabled_timestamp", "eligible_start_timestamp",
        "coverage_end_timestamp", "listing_source_ids",
        "market_order_source_ids", "status_intervals",
    }
    if not isinstance(market, dict) or set(market) != fields:
        raise MarketOrderStatusEvidenceError(
            f"markets[{index}] schema is invalid"
        )
    symbol = market["market_symbol"]
    if not isinstance(symbol, str) or symbol not in PAIR_BY_SYMBOL:
        raise MarketOrderStatusEvidenceError(
            f"markets[{index}] symbol is outside the frozen candidate universe"
        )
    if market["pair"] != PAIR_BY_SYMBOL[symbol]:
        raise MarketOrderStatusEvidenceError(
            f"{symbol} pair identity does not match its frozen market symbol"
        )
    if market["market_type"] != "SPOT":
        raise MarketOrderStatusEvidenceError(
            f"{symbol} is not a SPOT market"
        )
    if market["global_scope"] != "GLOBAL_PUBLIC_MARKET":
        raise MarketOrderStatusEvidenceError(
            f"{symbol} evidence is not global-market scoped"
        )

    listing = _timestamp(
        market["first_listing_timestamp"], f"{symbol}.first_listing_timestamp"
    )
    matching = _timestamp(
        market["first_matching_enabled_timestamp"],
        f"{symbol}.first_matching_enabled_timestamp",
    )
    market_orders = _timestamp(
        market["first_market_orders_enabled_timestamp"],
        f"{symbol}.first_market_orders_enabled_timestamp",
    )
    eligible = _timestamp(
        market["eligible_start_timestamp"], f"{symbol}.eligible_start_timestamp"
    )
    coverage_end = _timestamp(
        market["coverage_end_timestamp"], f"{symbol}.coverage_end_timestamp"
    )
    if not listing <= matching <= market_orders:
        raise MarketOrderStatusEvidenceError(
            f"{symbol} listing, matching and market-order timestamps are not chronological"
        )
    expected_eligible = max(
        FROZEN_START_TIMESTAMP, _ceil_hour(market_orders)
    )
    if eligible != expected_eligible:
        raise MarketOrderStatusEvidenceError(
            f"{symbol} eligible_start_timestamp does not follow the full market-order enable time"
        )
    if eligible % INTERVAL_SECONDS:
        raise MarketOrderStatusEvidenceError(
            f"{symbol} eligible start is not an hourly candle boundary"
        )
    if eligible >= requested_end or coverage_end != requested_end:
        raise MarketOrderStatusEvidenceError(
            f"{symbol} status coverage does not match the frozen research window end"
        )

    _referenced_sources(
        market["listing_source_ids"], sources,
        f"{symbol}.listing_source_ids", "LISTING_NOTICE",
    )
    _referenced_sources(
        market["market_order_source_ids"], sources,
        f"{symbol}.market_order_source_ids", "MARKET_STATUS_LEDGER",
    )

    intervals = market["status_intervals"]
    if not isinstance(intervals, list) or not intervals:
        raise MarketOrderStatusEvidenceError(
            f"{symbol} status intervals must cover the market research window"
        )
    required_interval_fields = {
        "start_timestamp", "end_timestamp", "market_type", "trading",
        "matching", "instant_and_market_orders", "source_ids",
    }
    cursor = eligible
    normalized = []
    allowed_states = {"Enabled", "Disabled"}
    for interval_index, interval in enumerate(intervals):
        if (
            not isinstance(interval, dict)
            or set(interval) != required_interval_fields
        ):
            raise MarketOrderStatusEvidenceError(
                f"{symbol} status interval {interval_index} schema is invalid"
            )
        start = _timestamp(
            interval["start_timestamp"],
            f"{symbol}.status_intervals[{interval_index}].start_timestamp",
        )
        end = _timestamp(
            interval["end_timestamp"],
            f"{symbol}.status_intervals[{interval_index}].end_timestamp",
        )
        if start != cursor or end <= start:
            raise MarketOrderStatusEvidenceError(
                f"{symbol} status intervals contain a gap, overlap or invalid boundary"
            )
        if interval["market_type"] != "SPOT":
            raise MarketOrderStatusEvidenceError(
                f"{symbol} status interval {interval_index} is not SPOT"
            )
        states = {}
        for field in ("trading", "matching", "instant_and_market_orders"):
            value = interval[field]
            if not isinstance(value, str) or value not in allowed_states:
                raise MarketOrderStatusEvidenceError(
                    f"{symbol} status interval {interval_index} has an unknown {field} state"
                )
            states[field] = value
        if (
            states["instant_and_market_orders"] == "Enabled"
            and (
                states["trading"] != "Enabled"
                or states["matching"] != "Enabled"
            )
        ):
            raise MarketOrderStatusEvidenceError(
                f"{symbol} status interval {interval_index} enables market orders while trading or matching is disabled"
            )
        _referenced_sources(
            interval["source_ids"], sources,
            f"{symbol}.status_intervals[{interval_index}].source_ids",
            "MARKET_STATUS_LEDGER",
        )
        normalized.append({
            "market_symbol": symbol,
            "pair": PAIR_BY_SYMBOL[symbol],
            "start_timestamp": start,
            "end_timestamp": end,
            "market_type": "SPOT",
            "trading": states["trading"],
            "matching": states["matching"],
            "instant_and_market_orders": states["instant_and_market_orders"],
            "source_ids": list(interval["source_ids"]),
        })
        cursor = end

    if cursor != coverage_end:
        raise MarketOrderStatusEvidenceError(
            f"{symbol} status timeline does not reach the frozen end boundary"
        )
    first = normalized[0]
    if not (
        first["trading"] == "Enabled"
        and first["matching"] == "Enabled"
        and first["instant_and_market_orders"] == "Enabled"
    ):
        raise MarketOrderStatusEvidenceError(
            f"{symbol} market is not fully market-order eligible at its first research candle"
        )
    return symbol, eligible, normalized


def verify_market_order_status_timeline(
    raw: bytes,
    *,
    expected_sha256: str | None,
    snapshot_root: Path | None,
) -> dict[str, Any]:
    """Verify a future-version full status timeline and return per-market intervals."""
    if not isinstance(raw, bytes) or not raw:
        raise MarketOrderStatusEvidenceError(
            "status timeline manifest must be non-empty bytes"
        )
    if len(raw) > MAX_EVIDENCE_BYTES:
        raise MarketOrderStatusEvidenceError(
            "status timeline manifest exceeds the 512 KiB limit"
        )
    if expected_sha256 is None:
        raise MarketOrderStatusEvidenceError(
            "accepted status timeline digest is not pinned"
        )
    expected = _sha(expected_sha256, "expected_sha256")
    try:
        manifest = json.loads(
            raw.decode("utf-8", errors="strict"),
            object_pairs_hook=_unique_object,
            parse_constant=_reject_constant,
        )
    except MarketOrderStatusEvidenceError:
        raise
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        raise MarketOrderStatusEvidenceError(
            "status timeline manifest is not strict UTF-8 JSON"
        ) from exc

    top_fields = {
        "schema_version", "preregistration_id", "candidate_symbols",
        "requested_window", "date_policy", "data_rights",
        "independent_review", "source_evidence", "markets",
    }
    if not isinstance(manifest, dict) or set(manifest) != top_fields:
        raise MarketOrderStatusEvidenceError(
            "status timeline top-level schema is invalid"
        )
    if (
        isinstance(manifest["schema_version"], bool)
        or manifest["schema_version"] != 1
    ):
        raise MarketOrderStatusEvidenceError(
            "unsupported status timeline schema version"
        )
    if manifest["preregistration_id"] != PREREGISTRATION_ID:
        raise MarketOrderStatusEvidenceError(
            "status timeline preregistration ID does not match V1"
        )
    if manifest["candidate_symbols"] != list(FROZEN_SYMBOLS):
        raise MarketOrderStatusEvidenceError(
            "status timeline candidate universe differs from the frozen seven-market set"
        )

    window = manifest["requested_window"]
    if not isinstance(window, dict) or set(window) != {
        "start_timestamp", "end_timestamp", "interval_seconds",
    }:
        raise MarketOrderStatusEvidenceError(
            "requested_window schema is invalid"
        )
    if window != {
        "start_timestamp": FROZEN_START_TIMESTAMP,
        "end_timestamp": FROZEN_END_TIMESTAMP,
        "interval_seconds": INTERVAL_SECONDS,
    }:
        raise MarketOrderStatusEvidenceError(
            "requested window differs from the frozen research end and interval"
        )

    digest = evidence_payload_sha256(manifest)
    if digest != expected:
        raise MarketOrderStatusEvidenceError(
            "status timeline evidence digest does not match its pinned SHA-256"
        )

    policy = manifest["date_policy"]
    if not isinstance(policy, dict) or set(policy) != {"status", "mode"}:
        raise MarketOrderStatusEvidenceError("date_policy schema is invalid")
    if (
        policy["status"] != "APPROVED"
        or policy["mode"] != "PER_MARKET_INCEPTION_GLOBAL_UTC_OOS_V1"
    ):
        raise MarketOrderStatusEvidenceError(
            "per-market inception date policy is not approved for this V1 schema"
        )

    sources = _source_index(
        manifest["source_evidence"], snapshot_root=snapshot_root
    )
    rights = manifest["data_rights"]
    if not isinstance(rights, dict) or set(rights) != {
        "status", "scope", "source_ids",
    }:
        raise MarketOrderStatusEvidenceError("data_rights schema is invalid")
    if (
        rights["status"] != "APPROVED_PERSONAL_NONCOMMERCIAL"
        or rights["scope"] != "PERSONAL_NONCOMMERCIAL_SPOT_RESEARCH"
    ):
        raise MarketOrderStatusEvidenceError(
            "personal noncommercial data rights are not explicitly accepted"
        )
    _referenced_sources(
        rights["source_ids"], sources, "data_rights.source_ids", "DATA_RIGHTS"
    )
    _verify_review(manifest["independent_review"], digest)

    markets = manifest["markets"]
    if not isinstance(markets, list) or len(markets) != len(FROZEN_SYMBOLS):
        raise MarketOrderStatusEvidenceError(
            "status timeline must include all seven frozen markets"
        )
    starts: dict[str, int] = {}
    timelines: dict[str, list[dict[str, Any]]] = {}
    for index, market in enumerate(markets):
        symbol, eligible, intervals = _verify_market(
            market, index, sources, FROZEN_END_TIMESTAMP
        )
        if symbol in starts:
            raise MarketOrderStatusEvidenceError(
                f"duplicate status timeline market {symbol}"
            )
        starts[symbol] = eligible
        timelines[symbol] = intervals
    if set(starts) != set(FROZEN_SYMBOLS):
        raise MarketOrderStatusEvidenceError(
            "status timeline does not cover the exact frozen market universe"
        )

    return {
        "status_timeline_sha256": digest,
        "preregistration_id": PREREGISTRATION_ID,
        "date_policy": policy["mode"],
        "market_count": len(starts),
        "eligible_start_by_symbol": starts,
        "status_intervals_by_symbol": timelines,
        "rights_verified": True,
        "independent_review_accepted": True,
    }


def load_verified_market_order_status_timeline(
    path: Path | None = None,
) -> dict[str, Any]:
    """Load a committed V1 manifest; fail closed until an exact digest is pinned."""
    manifest_path = (
        Path(path) if path is not None
        else Path(__file__).with_name(EVIDENCE_FILENAME)
    )
    try:
        with manifest_path.open("rb") as handle:
            raw = handle.read(MAX_EVIDENCE_BYTES + 1)
    except OSError as exc:
        raise MarketOrderStatusEvidenceError(
            "market-order status timeline manifest is unavailable"
        ) from exc
    return verify_market_order_status_timeline(
        raw,
        expected_sha256=EXPECTED_STATUS_TIMELINE_SHA256,
        snapshot_root=manifest_path.parent,
    )
