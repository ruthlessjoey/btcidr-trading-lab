"""Streaming byte-integrity verification for local research dataset candidates.

A matching digest proves byte identity relative to the supplied manifest only.
This helper deliberately never admits a dataset for research or PAPER use.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
from typing import Iterable
import json
import re

_SHA256_RE = re.compile(r"[0-9a-f]{64}")
_ID_RE = re.compile(r"[a-z0-9][a-z0-9._-]{2,63}")


@dataclass(frozen=True)
class ResearchDatasetManifest:
    dataset_id: str
    market_scope: str
    instrument_id: str
    venue_id: str
    timeframe_seconds: int
    window_start_utc: datetime
    window_end_utc: datetime
    captured_at_utc: datetime
    record_count: int
    byte_length: int
    data_sha256: str
    source_provider_id: str
    source_endpoint_id: str
    source_capture_id: str
    source_rights_evidence_id: str
    schema_version: int


@dataclass(frozen=True)
class DatasetIntegrityResult:
    dataset_id: str
    data_sha256: str
    manifest_sha256: str
    byte_length: int
    integrity_verified: bool = True
    research_admitted: bool = False
    paper_eligible: bool = False
    execution_authorized: bool = False
    admission_reason: str = "SOURCE_RIGHTS_AND_PROVENANCE_NOT_AUTHENTICATED"


def _identifier(value: object, field: str) -> None:
    if not isinstance(value, str) or _ID_RE.fullmatch(value) is None:
        raise ValueError(f"{field} must be a lowercase stable identifier")


def _utc(value: object, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)


def _positive_int(value: object, field: str) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{field} must be a positive integer")


def _validate_manifest(manifest: ResearchDatasetManifest) -> dict[str, object]:
    if not isinstance(manifest, ResearchDatasetManifest):
        raise TypeError("manifest must be ResearchDatasetManifest")
    for field in (
        "dataset_id", "market_scope", "instrument_id", "venue_id",
        "source_provider_id", "source_endpoint_id", "source_capture_id",
    ):
        _identifier(getattr(manifest, field), field)
    if not isinstance(manifest.source_rights_evidence_id, str) or not manifest.source_rights_evidence_id.strip():
        raise ValueError("source_rights_evidence_id is required")
    for field in ("timeframe_seconds", "record_count", "byte_length", "schema_version"):
        _positive_int(getattr(manifest, field), field)
    if manifest.schema_version != 1:
        raise ValueError("unsupported schema_version")
    if not isinstance(manifest.data_sha256, str) or _SHA256_RE.fullmatch(manifest.data_sha256) is None:
        raise ValueError("data_sha256 must be a lowercase SHA-256 digest")

    start = _utc(manifest.window_start_utc, "window_start_utc")
    end = _utc(manifest.window_end_utc, "window_end_utc")
    captured = _utc(manifest.captured_at_utc, "captured_at_utc")
    if not start < end:
        raise ValueError("dataset window must be positive")

    return {
        "dataset_id": manifest.dataset_id,
        "market_scope": manifest.market_scope,
        "instrument_id": manifest.instrument_id,
        "venue_id": manifest.venue_id,
        "timeframe_seconds": manifest.timeframe_seconds,
        "window_start_utc": start.isoformat(),
        "window_end_utc": end.isoformat(),
        "captured_at_utc": captured.isoformat(),
        "record_count": manifest.record_count,
        "byte_length": manifest.byte_length,
        "data_sha256": manifest.data_sha256,
        "source_provider_id": manifest.source_provider_id,
        "source_endpoint_id": manifest.source_endpoint_id,
        "source_capture_id": manifest.source_capture_id,
        "source_rights_evidence_id": manifest.source_rights_evidence_id,
        "schema_version": manifest.schema_version,
    }


def verify_dataset_stream(
    chunks: Iterable[bytes],
    manifest: ResearchDatasetManifest,
) -> DatasetIntegrityResult:
    """Stream local bytes and verify exact declared length and SHA-256."""
    payload = _validate_manifest(manifest)
    if isinstance(chunks, (bytes, bytearray, str)):
        raise TypeError("chunks must be an iterable of byte chunks, not one raw value")

    digest = sha256()
    observed_length = 0
    for chunk in chunks:
        if not isinstance(chunk, bytes):
            raise TypeError("every dataset chunk must be bytes")
        if not chunk:
            continue
        observed_length += len(chunk)
        if observed_length > manifest.byte_length:
            raise ValueError("dataset stream exceeds declared byte_length")
        digest.update(chunk)

    if observed_length != manifest.byte_length:
        raise ValueError("dataset stream length does not match manifest")
    actual_digest = digest.hexdigest()
    if actual_digest != manifest.data_sha256:
        raise ValueError("dataset stream SHA-256 does not match manifest")

    manifest_bytes = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("utf-8")
    return DatasetIntegrityResult(
        dataset_id=manifest.dataset_id,
        data_sha256=actual_digest,
        manifest_sha256=sha256(manifest_bytes).hexdigest(),
        byte_length=observed_length,
    )
