"""Submit Factory Docs to a Vercel project; explicit Refresh checks readiness once."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

from sandbox.deployments._progress import WaitingCheckpoint, _now_iso
from sandbox.vercel._client import VercelApi, VercelApiError
from sandbox.vercel._credentials import VercelCredentials, host_vercel_store
from sandbox.vercel._errors import VercelError
from sandbox.vercel._source import SourceDeployment
from sandbox.vercel._static import VercelCliPrebuilt

_FAILED_STATES = frozenset({"ERROR", "CANCELED", "CANCELLED"})


def _default_request(method: str, url: str, **kwargs: Any) -> httpx.Response:
    return httpx.request(method, url, **kwargs)


def verify_docs_deployment(
    target_url: str,
    commit: str,
    *,
    request: Callable[..., httpx.Response] | None = None,
    timeout: float = 120.0,
    interval: float = 2.0,
    clock: Callable[[], float] | None = None,
    sleep: Callable[[float], None] | None = None,
) -> dict[str, Any]:
    """Check once that the public docs URL reports the pinned commit in ``deploy-info.json``."""
    del timeout, interval, clock, sleep
    url = f"{target_url.rstrip('/')}/deploy-info.json"
    send = request or _default_request
    try:
        response = send(
            "GET", url, timeout=15, follow_redirects=False, headers={"Cache-Control": "no-cache"},
        )
    except httpx.HTTPError as exc:
        raise VercelError(f"Factory Docs at {target_url} did not respond: {exc}", status=502) from None
    if response.status_code != 200:
        raise VercelError(
            f"Factory Docs deploy-info.json returned HTTP {response.status_code}.", status=502,
        )
    try:
        payload = response.json()
    except ValueError as exc:
        raise VercelError("Factory Docs deploy-info.json was not JSON.", status=502) from exc
    if isinstance(payload, dict) and payload.get("commit") == commit:
        return payload
    live = payload.get("commit") if isinstance(payload, dict) else None
    raise VercelError(
        f"Factory Docs at {target_url} did not report {commit[:7]}: "
        f"deploy-info.json reports {live or 'no commit'}, expected {commit}.",
        status=502,
    )


def publish_docs_to_vercel(
    site_dir: Path,
    *,
    project_id: str,
    commit: str,
    target_url: str,
    repo_dir: Path | None = None,
    log_cb: Callable[[str], None] | None = None,
    credentials: VercelCredentials | None = None,
    deploy_fn: Callable[[Path, str, str], SourceDeployment] | None = None,
    api_factory: Callable[..., VercelApi] = VercelApi,
    request: Callable[..., httpx.Response] | None = None,
    timeout: float = 600.0,
    poll_interval: float = 5.0,
    verify_timeout: float = 120.0,
    verify_interval: float = 2.0,
    clock: Callable[[], float] | None = None,
    sleep: Callable[[float], None] | None = None,
) -> dict[str, Any]:
    """Upload prebuilt docs with the shared Vercel connection and return the created deployment."""
    del repo_dir, api_factory, request, timeout, poll_interval, verify_timeout, verify_interval, clock, sleep
    clean_project = (project_id or "").strip()
    if not clean_project:
        raise VercelError(
            "Set FACTORY_DOCS_VERCEL_PROJECT_ID in the deployment configuration snapshot.",
            status=503,
        )
    creds = credentials or VercelCredentials(host_vercel_store())
    connection = creds.connection()
    if connection is None:
        raise VercelError(
            "Vercel is not connected. Sign in under Settings → Connections first.",
            status=401, code="not_connected",
        )
    token = creds.access_token()
    connection = creds.connection() or connection
    if deploy_fn is None:
        scope = str(connection.get("team_id") or "").strip() or None
        deploy_fn = VercelCliPrebuilt(token, scope=scope).deploy
    if log_cb:
        log_cb(f"Publishing site/ to Vercel project '{clean_project}'...")
    created = deploy_fn(site_dir, clean_project, commit)
    state = str(created.state or "").upper()
    url = str(created.url or "").strip() or None
    if url and not url.startswith(("http://", "https://")):
        url = f"https://{url}"
    if log_cb:
        log_cb(f"Created Vercel deployment {created.id} ({url or 'no URL'}; {state or 'unknown'}).")
    return {"id": created.id, "url": url, "state": state}


def refresh_docs_deployment(
    checkpoint: WaitingCheckpoint,
    *,
    credentials: VercelCredentials | None = None,
    api_factory: Callable[..., VercelApi] = VercelApi,
    request: Callable[..., httpx.Response] | None = None,
) -> tuple[str, WaitingCheckpoint, str | None]:
    """Query the saved Vercel deployment once and verify deploy-info.json when READY."""
    base = checkpoint.touched(refresh_requested_at=None)
    now = _now_iso()
    deployment_id = checkpoint.deployment_ids.get("docs") or next(iter(checkpoint.deployment_ids.values()), None)
    target_url = str(checkpoint.plan.get("target_url") or "").strip()
    if not deployment_id or not target_url:
        message = "The Factory Docs waiting checkpoint has no deployment ID or target URL."
        return "failed", base.touched(last_refresh_at=now, error=message, provider_state="failed"), message
    try:
        creds = credentials or VercelCredentials(host_vercel_store())
        connection = creds.connection()
        if connection is None:
            raise VercelError(
                "Vercel is not connected. Sign in under Settings → Connections first.",
                status=401, code="not_connected",
            )
        token = creds.access_token()
        connection = creds.connection() or connection
        api = api_factory(token, team_id=connection.get("team_id"))
        deployment = api.deployment(deployment_id)
    except (VercelApiError, VercelError) as exc:
        message = str(exc).strip() or type(exc).__name__
        return "waiting", base.touched(last_refresh_at=now, error=message), message
    state = str(deployment.get("readyState") or deployment.get("state") or "").upper()
    cp = base.touched(
        last_refresh_at=now, provider_state=state,
        deployment_states={**checkpoint.deployment_states, "docs": state},
        error=None,
    )
    if state in _FAILED_STATES:
        message = f"Vercel documentation deployment {deployment_id} failed ({state})."
        return "failed", cp.touched(error=message), message
    if state != "READY":
        return "waiting", cp, None
    try:
        payload = verify_docs_deployment(target_url, checkpoint.commit, request=request)
    except VercelError as exc:
        message = str(exc)
        return "waiting", cp.touched(error=message), message
    plan = dict(checkpoint.plan)
    if payload.get("deployed_at"):
        plan["verified_at"] = payload["deployed_at"]
    return "ready", cp.touched(plan=plan, error=None), None
