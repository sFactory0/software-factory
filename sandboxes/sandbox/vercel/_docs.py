"""Publish Factory Docs to a dedicated Vercel project with the shared host-held connection."""

from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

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
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Wait until the public docs URL reports the pinned commit in ``deploy-info.json``."""
    url = f"{target_url.rstrip('/')}/deploy-info.json"
    send = request or _default_request
    deadline = clock() + timeout
    last_error = "no response"
    while True:
        try:
            response = send(
                "GET",
                url,
                timeout=15,
                follow_redirects=False,
                headers={"Cache-Control": "no-cache"},
            )
            if response.status_code == 200:
                payload = response.json()
                if isinstance(payload, dict) and payload.get("commit") == commit:
                    return payload
                live = payload.get("commit") if isinstance(payload, dict) else None
                last_error = f"deploy-info.json reports {live or 'no commit'}, expected {commit}."
            else:
                last_error = f"deploy-info.json returned HTTP {response.status_code}."
        except (httpx.HTTPError, ValueError) as exc:
            last_error = str(exc) or type(exc).__name__
        if clock() >= deadline:
            raise VercelError(
                f"Factory Docs at {target_url} did not report {commit[:7]}: {last_error}",
                status=502,
            )
        sleep(interval)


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
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Upload prebuilt docs with the shared Vercel connection, wait for READY, and verify the commit."""
    del repo_dir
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
            status=401,
            code="not_connected",
        )
    token = creds.access_token()
    connection = creds.connection() or connection
    if deploy_fn is None:
        scope = str(connection.get("team_id") or "").strip() or None
        deploy_fn = VercelCliPrebuilt(token, scope=scope).deploy
    if log_cb:
        log_cb(f"Publishing site/ to Vercel project '{clean_project}'...")
    created = deploy_fn(site_dir, clean_project, commit)
    if log_cb:
        log_cb(f"Created Vercel deployment {created.id} ({created.url or 'no URL'}).")
    state = str(created.state or "").upper()
    api = api_factory(token, team_id=connection.get("team_id"))
    deadline = clock() + timeout
    while state != "READY":
        if state in _FAILED_STATES:
            raise VercelError(
                f"Vercel documentation deployment {created.id} failed ({state}).",
                status=502,
            )
        if clock() >= deadline:
            raise VercelError(
                f"Vercel documentation deployment {created.id} did not become ready within {int(timeout)}s.",
                status=504,
            )
        sleep(poll_interval)
        try:
            deployment = api.deployment(created.id)
        except VercelApiError as exc:
            raise VercelError(str(exc), status=exc.status or 502) from None
        state = str(deployment.get("readyState") or deployment.get("state") or "").upper()
        if log_cb:
            log_cb(f"Vercel deployment {created.id}: {state or 'unknown'}")
    verify_docs_deployment(
        target_url,
        commit,
        request=request,
        timeout=verify_timeout,
        interval=verify_interval,
        clock=clock,
        sleep=sleep,
    )
    url = str(created.url or "").strip() or None
    if url and not url.startswith(("http://", "https://")):
        url = f"https://{url}"
    if log_cb:
        log_cb(
            f"Vercel deployment {created.id} is READY and "
            f"{target_url.rstrip('/')}/deploy-info.json reports {commit[:7]}."
        )
    return {"id": created.id, "url": url, "state": state}
