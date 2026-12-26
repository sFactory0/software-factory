"""Validation and persistence helpers for saved Vercel dashboard input markers."""

from __future__ import annotations

from collections.abc import Collection, Mapping
import re
from typing import Any

from sandbox.vercel._service import VercelError

ALL_DASHBOARD_KINDS = ("dashboard", "deployer")
INPUT_FINGERPRINTS_KEY = "input_fingerprints"
# Only the deployer's marker reaches Vercel, as the FACTORY_DEPLOYER_VERCEL_FINGERPRINT project variable (ADR 0215).
_VERCEL_MARKER_KIND = "deployer"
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


def refuse_unwritten_fingerprint_changes(
    previous: object, provided: Mapping[str, str], commit: str, kinds: Collection[str],
) -> None:
    """Refuses a changed deployer marker that no deployment at `commit` would carry to Vercel (issue #977).

    The marker reaches Vercel only as a project variable written with a deployment, and that write comes before the
    deployment it names. A call that submits nothing for the deployer must keep the marker held at this commit, so a
    different marker, or an absent held one, is refused before any write or save. A FAILED release is held at this
    commit like any other saved release. deploy uploads a FAILED release again with its marker instead of keeping it,
    so it never reaches this check. Other kinds, a call without a deployer marker, and a commit with no held deployer
    release or uncertain attempt are not refused.
    """
    kind = _VERCEL_MARKER_KIND
    if kind not in kinds or kind not in provided or not isinstance(previous, Mapping):
        return
    if not _held_at(previous, kind, commit) or saved_input_fingerprints(previous).get(kind) == provided[kind]:
        return
    raise VercelError(
        f"The Deployment Dashboard already has a submission at {commit[:7]}. This call would change its input marker "
        "without a Vercel deployment, so Vercel would keep its current value. Release a new commit to change the "
        "marker. No Vercel write or saved change was made.",
        status=409,
    )


def _held_at(previous: Mapping[str, Any], kind: str, commit: str) -> bool:
    """Whether the saved state holds this kind's release, in any state, or its uncertain attempt at `commit`.

    The held marker is the one Vercel is expected to carry at this commit. A deploy wrote it to the project variable
    before the deployment or attempt it saved. A record saved the marker its caller supplied for an existing deployment,
    and wrote nothing. A different marker would be saved without a write, so the caller refuses it.
    """
    deployments = previous.get("deployments") if isinstance(previous.get("deployments"), dict) else {}
    attempts = previous.get("submission_attempts") if isinstance(previous.get("submission_attempts"), dict) else {}
    commits = previous.get("deployment_commits") if isinstance(previous.get("deployment_commits"), dict) else {}
    saved, attempt = deployments.get(kind), attempts.get(kind)
    released = isinstance(saved, dict) and bool(saved.get("id")) and (
        str(commits.get(kind) or previous.get("commit") or "") == commit
    )
    attempted = isinstance(attempt, dict) and str(attempt.get("commit") or commit) == commit
    return released or attempted
