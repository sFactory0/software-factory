"""Explicit Vercel submissions for the two Factory dashboards.

Pages and bounded API handlers move to Vercel, while the stateful Factory Backend
stays on the host. Submission and readiness are separate: a deploy call creates the
two pinned deployments and returns; only an operator Refresh checks the provider and
the live production domains. No push, timer, or page read creates a deployment.

The dashboards are not connected to GitHub (ADR 0203). A release exports the pinned
commit from the source archive its caller uploaded (issue #782), or from a local checkout,
and hands that clean tree to the Vercel CLI, so no credential or working-tree file is
uploaded and no Git link is required.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from typing import Any

import httpx

from sandbox.provider_snapshots import ProviderSnapshotStore
from sandbox.vercel._client import VercelApi, VercelApiError
from sandbox.vercel._service import VercelError
from sandbox.vercel._markers import (
    ALL_DASHBOARD_KINDS, INPUT_FINGERPRINTS_KEY, refuse_unwritten_fingerprint_changes, saved_input_fingerprints,
    validated_input_fingerprints,
)
from sandbox.vercel._source import VercelCliSource
from sandbox.vercel._source_store import SourceArchiveStore, release_exporter

_COMMIT = re.compile(r"^[0-9a-f]{40}$")
DATASET = "vercel-dashboards"
SCOPE = "live"
_FAILED_STATES = frozenset({"ERROR", "CANCELED", "CANCELLED"})

_PROJECT_ENV = {
    "dashboard": "FACTORY_DASHBOARD_VERCEL_PROJECT_ID",
    "deployer": "FACTORY_DEPLOYER_VERCEL_PROJECT_ID",
}
# The Deployment Dashboard's input marker, written to its production scope and reported by its /api/health (ADR 0215).
DEPLOYER_MARKER_ENV = "FACTORY_DEPLOYER_VERCEL_FINGERPRINT"
# The live production origin, the health path, and the JSON field naming the built commit.
_PRODUCTION = {
    "dashboard": ("", "/api/health", "dashboard_commit"),
    "deployer": ("deploy.", "/api/status", "deployer_commit"),
}


def project_ids(env: dict[str, str] | None = None) -> dict[str, str]:
    values = env if env is not None else os.environ
    return {kind: (values.get(name) or "").strip() for kind, name in _PROJECT_ENV.items()}


def basic_auth(env: Mapping[str, str] | None = None) -> tuple[str, str] | None:
    """The Factory's Basic-auth pair when both values are available, never a partial pair."""
    from sandbox.config import resolve_web_ui_credentials

    credentials = resolve_web_ui_credentials(
        env=dict(env) if env is not None else None,
        enforce=False,
    )
    username = (credentials.get("WEB_UI_USERNAME") or "").strip()
    password = credentials.get("WEB_UI_PASSWORD") or ""
    return (username, password) if username and password else None


def production_endpoints(env: Mapping[str, str]) -> dict[str, tuple[str, str, str]]:
    """The public origins a Refresh verifies, derived from the one base domain."""
    base = str(env.get("APPS_BASE_DOMAIN") or "").strip().strip(".")
    if not base:
        raise VercelError(
            "Set APPS_BASE_DOMAIN so a refresh can verify the live dashboard domains.",
            status=503,
        )
    return {
        kind: (f"https://{prefix}{base}", path, commit_key)
        for kind, (prefix, path, commit_key) in _PRODUCTION.items()
    }


class VercelDashboardsService:
    """One saved release record for both dashboards; reads never call Vercel."""

    def __init__(
        self,
        snapshots: ProviderSnapshotStore,
        connection: Callable[[], dict[str, Any] | None],
        token: Callable[[], str],
        *,
        env: dict[str, str] | None = None,
        api_factory: Callable[..., VercelApi] = VercelApi,
        health: Callable[[str, tuple[str, str] | None], dict[str, Any]] | None = None,
        source_upload: Callable[[str, str], Any] | None = None,
        repository_root: Path | None = None,
        auth: tuple[str, str] | None = None,
        sources: SourceArchiveStore | None = None,
    ):
        self.snapshots = snapshots
        self.connection = connection
        self.token = token
        self.env = env if env is not None else os.environ
        self.api_factory = api_factory
        self.health = health or _http_health
        self.source_upload = source_upload
        self.repository_root = repository_root
        self.auth = auth if auth is not None else basic_auth(self.env)
        self.sources = sources

    def status(self) -> dict[str, Any]:
        row = self.snapshots.read(DATASET, SCOPE)
        if row is None:
            return {"available": False, "data": None, "refreshed_at": None, "attempted_at": None,
                    "error": None, "configured": all(project_ids(self.env).values())}
        payload = row.get("payload") if isinstance(row.get("payload"), dict) else None
        return {
            "available": payload is not None,
            "data": payload,
            "refreshed_at": row.get("refreshed_at"),
            "attempted_at": row.get("attempted_at"),
            "error": row.get("error"),
            "configured": all(project_ids(self.env).values()),
        }

    def deploy(self, commit: str, kinds: Iterable[str] | None = None, *,
               recover: bool = False, input_fingerprints: Mapping[str, str] | None = None,
               clear_absent: bool = False) -> dict[str, Any]:
        # clear_absent is the Core Factory Stack's own recovery (no operator recover flag): an uncertain attempt is
        # cleared only when Vercel's deployment list shows no deployment at that attempt's commit.
        clean = _valid_commit(commit)
        selected = _selected_kinds(kinds)
        provided_markers = validated_input_fingerprints(input_fingerprints)
        connection = self.connection()
        if connection is None:
            raise VercelError("Vercel is not connected. Sign in under Settings → Connections first.", status=401)
        ids = _configured_projects(self.env)
        token = self.token()
        api = self.api_factory(token, team_id=connection.get("team_id"))
        upload = self._upload(token, connection)
        previous = self.status().get("data")
        previous = previous if isinstance(previous, dict) else {}
        previous_deployments = previous.get("deployments") if isinstance(previous.get("deployments"), dict) else {}
        previous_commits = previous.get("deployment_commits") if isinstance(previous.get("deployment_commits"), dict) else {}
        previous_commit = str(previous.get("commit") or "") or None
        markers = saved_input_fingerprints(previous)
        for kind, value in provided_markers.items():
            if kind in selected:
                markers[kind] = value
        attempts = _attempts(previous)
        deployments: dict[str, Any] = {}
        deployment_commits: dict[str, str] = {}
        for kind in ALL_DASHBOARD_KINDS:
            if kind in selected:
                continue
            saved = previous_deployments.get(kind)
            if isinstance(saved, dict):
                deployments[kind] = dict(saved)
                deployment_commits[kind] = str(previous_commits.get(kind) or previous_commit or clean)
        to_upload: list[str] = []
        resolved = False
        for kind in selected:
            saved = previous_deployments.get(kind)
            saved_commit = str(previous_commits.get(kind) or previous_commit or "")
            if (
                isinstance(saved, dict)
                and saved.get("id")
                and saved_commit == clean
                and str(saved.get("state") or "").upper() not in _FAILED_STATES
            ):
                deployments[kind] = dict(saved)
                deployment_commits[kind] = clean
                attempts.pop(kind, None)
                continue
            attempt = attempts.get(kind)
            if isinstance(attempt, dict):
                attempt_commit = str(attempt.get("commit") or clean)
                found = None
                if attempt_commit == clean or clear_absent:
                    try:
                        found = _matching_deployment(api.deployments(ids[kind]), attempt_commit)
                    except VercelApiError as exc:
                        raise VercelError(str(exc), status=exc.status or 502) from None
                if found is not None and attempt_commit == clean:
                    deployments[kind] = _deployment_from_row(found)
                    deployment_commits[kind] = clean
                    attempts.pop(kind, None)
                    resolved = True
                    continue
                if not (recover or (clear_absent and found is None)):
                    raise VercelError(
                        f"The Vercel dashboard submission for {kind} at "
                        f"{attempt_commit[:7] or 'an earlier commit'} has an uncertain outcome. "
                        "Check Vercel, then retry with explicit recovery.",
                        status=409,
                    )
                attempts.pop(kind, None)
            to_upload.append(kind)
        # A FAILED release is uploaded again with its marker, so only kinds that submit nothing are checked here.
        refuse_unwritten_fingerprint_changes(previous, provided_markers, clean, set(selected) - set(to_upload))
        for kind in to_upload:
            if kind not in provided_markers:
                markers.pop(kind, None)
        payload = {
            "commit": clean,
            "deployments": deployments,
            "deployment_commits": deployment_commits,
            "complete": False,
            "submitted_at": _now(),
            "target_kinds": list(selected),
            "submission_attempts": attempts,
            INPUT_FINGERPRINTS_KEY: markers,
        }
        if resolved:
            self.snapshots.save_success(DATASET, SCOPE, payload, _now())
        if not to_upload:
            self.snapshots.save_success(DATASET, SCOPE, payload, _now())
            return self.status()
        # A release (`vercel deploy --prod`) targets production only. Every role is declared before the first
        # deployment, so a refused write for one project leaves no dashboard deployment behind (issue #765).
        for kind in to_upload:
            try:
                api.set_instance_role(ids[kind], "production")
            except Exception as exc:  # noqa: BLE001 - any failed role write stops the release before a deployment
                message = (f"Could not set FACTORY_INSTANCE_ROLE on the {kind} Vercel project's production scope; "
                           f"no deployment was created. {str(exc).strip() or type(exc).__name__}")
                self.snapshots.save_failure(DATASET, SCOPE, message, _now())
                raise VercelError(message, status=getattr(exc, "status", None) or 502) from None
        try:
            for kind in to_upload:
                # The project keeps the marker, so a later build without --build-env still names its commit.
                api.set_project_env(ids[kind], "NEXT_PUBLIC_DASHBOARD_COMMIT", clean)
                if kind == "deployer":
                    # Written before the attempt is recorded, so a refused write leaves no submission. An unmarked
                    # release writes an empty value, so a previous release's marker never reports.
                    api.set_project_env(ids[kind], DEPLOYER_MARKER_ENV, provided_markers.get(kind, ""))
                attempts[kind] = {
                    "commit": clean, "project_id": ids[kind], "state": "submitting", "started_at": _now(),
                }
                payload["submission_attempts"] = attempts
                self.snapshots.save_success(DATASET, SCOPE, payload, _now())
                try:
                    deployments[kind] = _deployment_record(upload(clean, ids[kind]))
                except Exception as exc:  # noqa: BLE001 - preserve the uncertain attempt before reporting
                    message = str(exc).strip() or type(exc).__name__
                    attempts[kind] = {
                        **attempts.get(kind, {}), "state": "uncertain",
                        "error": message[:500], "failed_at": _now(),
                    }
                    payload["deployments"] = deployments
                    payload["deployment_commits"] = deployment_commits
                    payload["submission_attempts"] = attempts
                    self.snapshots.save_success(DATASET, SCOPE, payload, _now())
                    self.snapshots.save_failure(DATASET, SCOPE, message, _now())
                    if isinstance(exc, VercelApiError):
                        raise VercelError(str(exc), status=exc.status or 502) from None
                    if isinstance(exc, VercelError):
                        raise
                    raise VercelError(message, status=502) from None
                deployment_commits[kind] = clean
                attempts.pop(kind, None)
                payload["deployments"] = deployments
                payload["deployment_commits"] = deployment_commits
                payload["submission_attempts"] = attempts
                self.snapshots.save_success(DATASET, SCOPE, payload, _now())
        except VercelApiError as exc:
            self.snapshots.save_failure(DATASET, SCOPE, str(exc), _now())
            raise VercelError(str(exc), status=exc.status or 502) from None
        payload["submitted_at"] = _now()
        self.snapshots.save_success(DATASET, SCOPE, payload, _now())
        return self.status()

    def record(self, commit: str, *, input_fingerprints: Mapping[str, str] | None = None) -> dict[str, Any]:
        """Save an existing production release, for a CLI deployment made outside this command."""
        clean = _valid_commit(commit)
        provided_markers = validated_input_fingerprints(input_fingerprints)
        connection = self.connection()
        if connection is None:
            raise VercelError("Vercel is not connected. Sign in under Settings → Connections first.", status=401)
        ids = _configured_projects(self.env)
        api = self.api_factory(self.token(), team_id=connection.get("team_id"))
        previous = self.status().get("data")
        refuse_unwritten_fingerprint_changes(previous, provided_markers, clean, ids)
        deployments: dict[str, Any] = {}
        try:
            for kind, project_id in ids.items():
                found = _matching_deployment(api.deployments(project_id), clean)
                if found is None:
                    raise VercelError(
                        f"No production deployment of {project_id} records factoryCommit {clean}. "
                        "Deploy it first, then record it.",
                        status=404,
                    )
                deployments[kind] = _deployment_from_row(found)
        except VercelApiError as exc:
            raise VercelError(str(exc), status=exc.status or 502) from None
        attempts = _attempts(previous if isinstance(previous, dict) else {})
        for kind in deployments:
            attempt = attempts.get(kind)
            if isinstance(attempt, dict) and str(attempt.get("commit") or clean) == clean:
                attempts.pop(kind, None)
        payload = {
            "commit": clean,
            "deployments": deployments,
            "deployment_commits": {kind: clean for kind in deployments},
            "complete": False,
            "submitted_at": _now(),
            "target_kinds": list(deployments),
            "submission_attempts": attempts,
            INPUT_FINGERPRINTS_KEY: {
                kind: provided_markers[kind] for kind in deployments if kind in provided_markers
            },
        }
        self.snapshots.save_success(DATASET, SCOPE, payload, _now())
        return self.status()

    def refresh(self, kinds: Iterable[str] | None = None) -> dict[str, Any]:
        current = self.status()
        payload = current.get("data")
        if not isinstance(payload, dict):
            raise VercelError("No dashboard release has been submitted yet.", status=404)
        selected = _selected_kinds(kinds) if kinds is not None else None
        connection = self.connection()
        if connection is None:
            raise VercelError("Vercel is not connected. Sign in under Settings → Connections first.", status=401)
        ids = project_ids(self.env)
        deployments = {key: dict(value) for key, value in payload.get("deployments", {}).items()
                       if isinstance(value, dict)}
        targets = [kind for kind in deployments if selected is None or kind in selected]
        if any(not ids.get(kind) for kind in targets):
            raise VercelError("Dashboard Vercel project IDs are not configured.", status=503)
        endpoints = production_endpoints(self.env)
        api = self.api_factory(self.token(), team_id=connection.get("team_id"))
        expected_commits = payload.get("deployment_commits") if isinstance(payload.get("deployment_commits"), dict) else {}
        selected_set = set(selected) if selected is not None else None
        try:
            for kind, saved in deployments.items():
                if selected_set is not None and kind not in selected_set:
                    continue
                if not saved.get("id"):
                    continue
                deployment = api.deployment(str(saved["id"]))
                saved["url"] = _absolute_url(deployment.get("url") or saved.get("url"))
                saved["state"] = deployment.get("readyState") or saved.get("state")
                endpoint = endpoints.get(kind)
                if endpoint is None:
                    raise VercelError(f"Dashboard kind {kind!r} has no production endpoint.", status=500)
                origin, path, commit_key = endpoint
                saved["production_url"] = origin
                expected_commit = expected_commits.get(kind) or payload.get("commit")
                if saved["state"] == "READY":
                    health = self.health(f"{origin}{path}", self.auth)
                    saved["health_commit"] = health.get(commit_key)
                    saved["verified"] = saved["health_commit"] == expected_commit
                else:
                    saved["health_commit"] = None
                    saved["verified"] = False
        except VercelApiError as exc:
            self.snapshots.save_failure(DATASET, SCOPE, str(exc), _now())
            return self.status()
        except Exception as exc:  # noqa: BLE001 - a health failure is part of the saved result
            self.snapshots.save_failure(DATASET, SCOPE, str(exc) or type(exc).__name__, _now())
            return self.status()
        payload = {**payload, "deployments": deployments}
        payload["complete"] = _release_complete(payload, deployments)
        self.snapshots.save_success(DATASET, SCOPE, payload, _now())
        return self.status()

    def _upload(self, token: str, connection: dict[str, Any]) -> Callable[[str, str], Any]:
        if self.source_upload is not None:
            return self.source_upload
        from sandbox.config import resolve_factory_root

        root = self.repository_root or resolve_factory_root()
        scope = str(connection.get("team_id") or "").strip() or None
        return VercelCliSource(
            root, token, scope=scope, exporter=release_exporter(root, self.env, self.sources),
        ).deploy


def _selected_kinds(kinds: Iterable[str] | None) -> tuple[str, ...]:
    selected = tuple(dict.fromkeys(kinds)) if kinds is not None else ALL_DASHBOARD_KINDS
    unknown = [kind for kind in selected if kind not in ALL_DASHBOARD_KINDS]
    if unknown:
        raise VercelError(f"Unknown Vercel dashboard kind(s): {', '.join(unknown)}.", status=400)
    return selected


def _attempts(payload: Mapping[str, Any]) -> dict[str, Any]:
    raw = payload.get("submission_attempts")
    if not isinstance(raw, dict):
        return {}
    return {kind: dict(value) for kind, value in raw.items() if isinstance(value, dict)}


def _release_complete(payload: Mapping[str, Any], deployments: Mapping[str, Any]) -> bool:
    if not deployments or payload.get("submission_attempts"):
        return False
    if not all(
        isinstance(item, dict) and item.get("state") == "READY" and item.get("verified")
        for item in deployments.values()
    ):
        return False
    targets = payload.get("target_kinds")
    commit = str(payload.get("commit") or "")
    commits = payload.get("deployment_commits") if isinstance(payload.get("deployment_commits"), dict) else {}
    if isinstance(targets, list) and targets:
        return all(
            isinstance(deployments.get(kind), dict)
            and str(commits.get(kind) or commit) == commit
            for kind in targets
        )
    return True


def _valid_commit(commit: str) -> str:
    clean = (commit or "").strip()
    if not _COMMIT.fullmatch(clean):
        raise VercelError("A full 40-character commit is required for a dashboard release.", status=400)
    return clean


def _configured_projects(env: Mapping[str, str]) -> dict[str, str]:
    ids = project_ids(dict(env))
    missing = [name for name, value in ids.items() if not value]
    if missing:
        raise VercelError(
            "Set FACTORY_DASHBOARD_VERCEL_PROJECT_ID and FACTORY_DEPLOYER_VERCEL_PROJECT_ID first.",
            status=503,
        )
    return ids


def _matching_deployment(rows: list[dict[str, Any]], commit: str) -> dict[str, Any] | None:
    for row in rows:
        meta = row.get("meta") if isinstance(row.get("meta"), dict) else {}
        if str(meta.get("factoryCommit") or "") == commit:
            return row
    return None


def _deployment_from_row(found: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(found.get("uid") or found.get("id") or ""),
        "url": _absolute_url(found.get("url")),
        "state": found.get("readyState"),
        "verified": False,
        "health_commit": None,
    }


def _deployment_record(created: Any) -> dict[str, Any]:
    if hasattr(created, "id"):
        identifier = str(created.id or "").strip()
        url = _absolute_url(getattr(created, "url", None))
        state = getattr(created, "state", None)
    else:
        identifier = str((created or {}).get("id") or "").strip()
        url = _absolute_url((created or {}).get("url"))
        state = (created or {}).get("state")
    if not identifier:
        raise VercelError("The Vercel CLI reported a deployment without an id.")
    return {"id": identifier, "url": url, "state": state, "verified": False, "health_commit": None}


def _absolute_url(value: Any) -> str | None:
    text = str(value or "").strip()
    if not text:
        return None
    return text if text.startswith(("https://", "http://")) else f"https://{text}"


def _now() -> str:
    from sandbox.apps._models import utc_now_iso

    return utc_now_iso()


def _http_health(url: str, auth: tuple[str, str] | None = None) -> dict[str, Any]:
    response = httpx.get(url, timeout=15, follow_redirects=False, auth=auth)
    response.raise_for_status()
    data = response.json()
    return data if isinstance(data, dict) else {}
