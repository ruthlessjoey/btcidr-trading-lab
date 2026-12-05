"""Verify exact canonical parameter bytes against a preregistered hypothesis.

This offline helper verifies byte identity only. It does not interpret parameter
semantics, prove the implementation follows them, authenticate signatures, or
grant PAPER/LIVE authority.
"""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import json
import re

from .strategy_hypotheses import (
    StrategyHypothesis,
    canonical_hypothesis_sha256,
)

MAX_PARAMETER_BYTES = 64 * 1024
_SHA256_RE = re.compile(r"[0-9a-f]{64}\\Z")


@dataclass(frozen=True)
class VerifiedParameterBytes:
    sha256: str
    byte_length: int


def _reject_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("parameter JSON must not contain duplicate object keys")
        result[key] = value
    return result


def _reject_nonstandard_constant(value: str) -> None:
    raise ValueError(f"non-standard JSON constant is forbidden: {value}")


def verify_parameter_bytes(parameter_bytes: bytes, expected_sha256: str) -> VerifiedParameterBytes:
    """Require bounded, canonical UTF-8 JSON object bytes and an exact digest."""
    if not isinstance(parameter_bytes, bytes):
        raise TypeError("parameter_bytes must be bytes")
    if not parameter_bytes or len(parameter_bytes) > MAX_PARAMETER_BYTES:
        raise ValueError("parameter bytes must be between 1 and 65536 bytes")
    if not isinstance(expected_sha256, str) or _SHA256_RE.fullmatch(expected_sha256) is None:
        raise ValueError("expected_sha256 must be a lowercase SHA-256 digest")

    try:
        parsed = json.loads(
            parameter_bytes.decode("utf-8"),
            object_pairs_hook=_reject_duplicate_keys,
            parse_constant=_reject_nonstandard_constant,
        )
        if not isinstance(parsed, dict) or not parsed:
            raise ValueError("parameter JSON root must be a non-empty object")
        canonical = json.dumps(
            parsed,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
            allow_nan=False,
        ).encode("utf-8")
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        raise ValueError("parameter bytes must be valid bounded UTF-8 JSON") from exc

    if canonical != parameter_bytes:
        raise ValueError("parameter JSON bytes are not in the required canonical encoding")

    actual = sha256(parameter_bytes).hexdigest()
    if actual != expected_sha256:
        raise ValueError("parameter byte digest does not match expected_sha256")
    return VerifiedParameterBytes(sha256=actual, byte_length=len(parameter_bytes))


def verify_hypothesis_parameters(
    hypothesis: StrategyHypothesis,
    parameter_bytes: bytes,
) -> VerifiedParameterBytes:
    """Verify parameter bytes against the exact digest frozen in a hypothesis."""
    if not isinstance(hypothesis, StrategyHypothesis):
        raise TypeError("hypothesis must be StrategyHypothesis")
    canonical_hypothesis_sha256(hypothesis)  # validate the frozen declaration
    return verify_parameter_bytes(parameter_bytes, hypothesis.parameter_sha256)
