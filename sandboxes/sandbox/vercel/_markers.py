"""Validation and persistence helpers for saved Vercel dashboard input markers."""

from __future__ import annotations

from collections.abc import Mapping
import re
from typing import Any

from sandbox.vercel._service import VercelError

ALL_DASHBOARD_KINDS = ("dashboard", "deployer")
INPUT_FINGERPRINTS_KEY = "input_fingerprints"
_FINGERPRINT = re.compile(r"^[0-9a-f]{64}$")


def validated_input_fingerprints(raw: Mapping[str, str] | None) -> dict[str, str]:
    """Validates caller-supplied pinned input markers; unknown kinds and malformed values are refused."""
    if raw is None:
        return {}
    if not isinstance(raw, Mapping):
        raise VercelError("Dashboard input fingerprints must be a mapping of kind to fingerprint.", status=400)
    clean: dict[str, str] = {}
    for kind, value in raw.items():
        if kind not in ALL_DASHBOARD_KINDS:
            raise VercelError(f"Unknown Vercel dashboard kind(s): {kind}.", status=400)
        marker = value.strip() if isinstance(value, str) else ""
        if not _FINGERPRINT.fullmatch(marker):
            raise VercelError(
                f"Dashboard input fingerprint for {kind} must be a full lowercase SHA-256 digest.",
                status=400,
            )
        clean[kind] = marker
    return clean


def saved_input_fingerprints(payload: Mapping[str, Any]) -> dict[str, str]:
    """Returns the valid saved per-kind markers, ignoring malformed or legacy entries."""
    raw = payload.get(INPUT_FINGERPRINTS_KEY)
    if not isinstance(raw, dict):
        return {}
    return {
        kind: value for kind, value in raw.items()
        if kind in ALL_DASHBOARD_KINDS and isinstance(value, str) and _FINGERPRINT.fullmatch(value)
    }
