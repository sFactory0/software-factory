"""Submit or refresh the Vercel-hosted Factory Dashboard release without waiting inside a job.

Submission persists an awaiting-verification checkpoint and exits. Only an explicit Refresh
deployment status queries the verified Factory Backend's saved Vercel state once and verifies
the live domain commit through the host API.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

import httpx

from sandbox.host_api import resolve_host_api_origin
from ._progress import ProviderWaitFailed, WaitingCheckpoint, WaitingForProvider, _now_iso
from ._source import validate_commit
from ._usage_canary import verify_public_usage

_FAILED_STATES = frozenset({"ERROR", "CANCELED", "CANCELLED"})


class VercelReleaseError(RuntimeError):
    """A Vercel dashboard release could not be started or verified."""


def _default_request(method: str, url: str, **kwargs: Any) -> httpx.Response:
    return httpx.request(method, url, **kwargs)


def _detail(response: httpx.Response) -> str:
    try:
        body = response.json()
    except Exception:  # noqa: BLE001 - diagnostics must never hide the status
        body = None
    if isinstance(body, dict):
        value = body.get("detail") or body.get("error") or body.get("message")
        if isinstance(value, str) and value.strip():
            return value.strip()[:400]
    text = getattr(response, "text", "") or ""
    return text.strip()[:400] or f"HTTP {response.status_code}"


def _upload_source(send: Callable[..., httpx.Response], origin: str, auth: tuple[str, str], commit: str,
                   archive: bytes) -> None:
    """Send the pinned commit's archive, which the Factory Backend exports before it uploads to Vercel (issue #782)."""
    response = send(
        "PUT",
        f"{origin}/api/vercel/source/{commit}",
        auth=auth,
        content=archive,
        headers={"Content-Type": "application/x-tar"},
        timeout=600,
    )
    if response.status_code in (404, 405):
        raise VercelReleaseError(
            "The Factory Backend does not accept source archive uploads yet; upgrade the Factory Backend, then retry."
        )
    _checked(response, f"upload the source archive for {commit[:7]}")


def _checked(response: httpx.Response, action: str) -> dict[str, Any]:
    if response.status_code >= 400:
        raise VercelReleaseError(
            f"Could not {action} (HTTP {response.status_code}): {_detail(response)}"
        )
    try:
        body = response.json()
    except ValueError as exc:
        raise VercelReleaseError(f"Could not {action}: the response was not JSON.") from exc
    if not isinstance(body, dict):
        raise VercelReleaseError(f"Could not {action}: the response was not a JSON object.")
    return body


def _summary(data: Mapping[str, Any], kinds: list[str] | None = None) -> str:
    deployments = data.get("deployments")
    if not isinstance(deployments, dict):
        return "waiting for deployment state"
    parts: list[str] = []
    for kind in sorted(deployments):
        if kinds is not None and kind not in kinds:
            continue
        item = deployments[kind]
        if not isinstance(item, dict):
            continue
        state = str(item.get("state") or "unknown")
        verified = " verified" if item.get("verified") else ""
        parts.append(f"{kind} {state}{verified}")
    return ", ".join(parts) or "waiting for deployment state"


def _failed_parts(data: Mapping[str, Any], kinds: list[str] | None = None) -> list[str]:
    deployments = data.get("deployments")
    if not isinstance(deployments, dict):
        return []
    return [
        f"{kind} {item.get('state')}"
        for kind, item in sorted(deployments.items())
        if (kinds is None or kind in kinds)
        and isinstance(item, dict) and str(item.get("state") or "").upper() in _FAILED_STATES
    ]


def _requested_complete(data: Mapping[str, Any], commit: str, kinds: list[str] | None) -> bool:
    if kinds is None:
        return data.get("complete") is True
    deployments = data.get("deployments") if isinstance(data.get("deployments"), dict) else {}
    commits = data.get("deployment_commits") if isinstance(data.get("deployment_commits"), dict) else {}
    return all(
        isinstance(deployments.get(kind), dict)
        and deployments[kind].get("state") == "READY"
        and deployments[kind].get("verified") is True
        and str(commits.get(kind) or data.get("commit") or "") == commit
        for kind in kinds
    )


def _checkpoint(
    data: Mapping[str, Any], *, commit: str, kinds: list[str] | None, plan: Mapping[str, Any] | None,
    stack: str | None, backend_verified: bool, host_verified: bool, compatibility_verified: bool,
    message: str | None = None, provider_state: str | None = None,
) -> WaitingCheckpoint:
    deployments = data.get("deployments") if isinstance(data.get("deployments"), dict) else {}
    commits = data.get("deployment_commits") if isinstance(data.get("deployment_commits"), dict) else {}
    selected = [k for k in deployments if kinds is None or k in kinds]
    ids = {
        kind: str(deployments[kind].get("id"))
        for kind in selected
        if isinstance(deployments[kind], dict) and deployments[kind].get("id")
    }
    states = {
        kind: str(deployments[kind].get("state") or "unknown").upper()
        for kind in selected if isinstance(deployments[kind], dict)
    }
    deployment_commits = {
        kind: str(commits.get(kind) or data.get("commit") or commit) for kind in selected
    }
    primary = kinds[0] if kinds and len(kinds) == 1 else "dashboards"
    return WaitingCheckpoint.create(
        wait_kind="deployment", kind=primary, stack=stack, commit=commit, plan=dict(plan or {}),
        deployment_ids=ids, deployment_commits=deployment_commits, deployment_states=states,
        backend_verified=backend_verified, host_verified=host_verified,
        compatibility_verified=compatibility_verified,
        provider_state=provider_state or _summary(data, kinds), error=message,
    )


def release_vercel_dashboards(
    *,
    domain: str,
    values: dict[str, str],
    auth: tuple[str, str],
    commit: str,
    log: Callable[[str], None],
    kinds: list[str] | None = None,
    stack: str | None = None,
    plan: Mapping[str, Any] | None = None,
    checkpoint: WaitingCheckpoint | None = None,
    backend_verified: bool = True,
    host_verified: bool = True,
    compatibility_verified: bool = True,
    timeout: float | None = None,
    poll_interval: float | None = None,
    clock: Callable[[], float] | None = None,
    sleep: Callable[[float], None] | None = None,
    request: Callable[..., httpx.Response] | None = None,
    verify_usage: Callable[[str, tuple[str, str]], None] = verify_public_usage,
    source_archive: Callable[[], bytes] | None = None,
) -> dict[str, Any]:
    del timeout, poll_interval, clock, sleep
    validate_commit(commit)
    api_origin = resolve_host_api_origin(domain, dotenv=values).rstrip("/")
    send = request or _default_request
    requested_kinds = list(kinds) if kinds is not None else None

    def call(method: str, path: str, *, timeout_seconds: float, json: dict[str, Any] | None = None) -> dict[str, Any]:
        response = send(
            method,
            f"{api_origin}{path}",
            auth=auth,
            json=json,
            timeout=timeout_seconds,
        )
        return _checked(response, f"{method} {path}")

    if checkpoint is not None and checkpoint.wait_kind == "deployment" and checkpoint.refresh_requested_at:
        base = checkpoint.touched(refresh_requested_at=None)
        refresh_body = {"kinds": requested_kinds} if requested_kinds is not None else None
        try:
            status = call(
                "POST", "/api/vercel/dashboards/refresh", timeout_seconds=120, json=refresh_body,
            )
        except VercelReleaseError as exc:
            failed = base.touched(last_refresh_at=_now_iso(), error=str(exc), provider_state="refresh_failed")
            raise ProviderWaitFailed(failed, str(exc)) from None
        data = status.get("data") if isinstance(status.get("data"), dict) else None
        now = _now_iso()
        current = data.get("commit") if isinstance(data, dict) else None
        if current != commit:
            message = f"The saved Vercel release is at {current or 'no commit'}, expected {commit}."
            failed = base.touched(last_refresh_at=now, error=message, provider_state="commit_mismatch")
            raise ProviderWaitFailed(failed, message)
        assert isinstance(data, dict)
        failed_parts = _failed_parts(data, requested_kinds)
        if failed_parts:
            detail = status.get("error") or ", ".join(failed_parts)
            message = f"Vercel Dashboard deployment failed for {commit[:7]}: {detail}."
            cp = _checkpoint(
                data, commit=commit, kinds=requested_kinds, plan=base.plan, stack=base.stack,
                backend_verified=base.backend_verified or backend_verified,
                host_verified=base.host_verified or host_verified,
                compatibility_verified=base.compatibility_verified or compatibility_verified,
                message=message, provider_state=", ".join(failed_parts),
            ).touched(started_at=base.started_at, last_refresh_at=now)
            raise ProviderWaitFailed(cp, message)
        summary = _summary(data, requested_kinds)
        log(f"Vercel Dashboards: {summary}")
        if _requested_complete(data, commit, requested_kinds):
            verify_usage(api_origin, auth)
            log("✓ Vercel Dashboards are live at the pinned commit.")
            return data
        cp = _checkpoint(
            data, commit=commit, kinds=requested_kinds, plan=base.plan, stack=base.stack,
            backend_verified=base.backend_verified or backend_verified,
            host_verified=base.host_verified or host_verified,
            compatibility_verified=base.compatibility_verified or compatibility_verified,
            message=str(status["error"]) if status.get("error") else None,
        ).touched(started_at=base.started_at, last_refresh_at=now)
        raise WaitingForProvider(cp, f"Vercel Dashboards are waiting: {summary}.")

    status = call("GET", "/api/vercel/dashboards", timeout_seconds=60)
    data = status.get("data") if isinstance(status.get("data"), dict) else None
    deployment_commits = (
        data.get("deployment_commits") if isinstance(data, dict) and isinstance(data.get("deployment_commits"), dict) else {}
    )
    covers_requested = (
        requested_kinds is None
        or (
            isinstance(data, dict)
            and all(
                kind in (data.get("deployments") or {})
                and str(deployment_commits.get(kind) or data.get("commit")) == commit
                for kind in requested_kinds
            )
        )
    )
    skip_submit = (
        isinstance(data, dict)
        and data.get("commit") == commit
        and covers_requested
        and not _failed_parts(data, requested_kinds)
        and status.get("error") is None
    )
    if skip_submit:
        assert isinstance(data, dict)
        if _requested_complete(data, commit, requested_kinds):
            verify_usage(api_origin, auth)
            log("✓ Vercel Dashboards are live at the pinned commit.")
            return data
        log(f"Vercel dashboard release for {commit[:7]} is already submitted; waiting for explicit Refresh deployment status.")
        cp = _checkpoint(
            data, commit=commit, kinds=requested_kinds, plan=plan, stack=stack,
            backend_verified=backend_verified, host_verified=host_verified,
            compatibility_verified=compatibility_verified,
        )
        raise WaitingForProvider(cp, f"Vercel Dashboards are waiting: {_summary(data, requested_kinds)}.")
    log(f"Releasing Vercel Dashboards at {commit[:7]}...")
    if source_archive is None:
        raise VercelReleaseError(f"The release of {commit[:7]} needs the pinned commit's source archive.")
    _upload_source(send, api_origin, auth, commit, source_archive())
    body: dict[str, Any] = {"commit": commit}
    if requested_kinds is not None:
        body["kinds"] = requested_kinds
    submitted = call("POST", "/api/vercel/dashboards/deploy", timeout_seconds=600, json=body)
    data = submitted.get("data") if isinstance(submitted.get("data"), dict) else None
    if not isinstance(data, dict) or data.get("commit") != commit:
        raise VercelReleaseError(
            f"The Factory Backend did not record a Vercel dashboard release for {commit[:7]}."
        )
    if requested_kinds is None:
        log("✓ Vercel dashboard deployments submitted for both projects; waiting for explicit Refresh deployment status.")
    else:
        log(
            f"✓ Vercel dashboard deployment submitted for {', '.join(requested_kinds)}; "
            "waiting for explicit Refresh deployment status."
        )
    cp = _checkpoint(
        data, commit=commit, kinds=requested_kinds, plan=plan, stack=stack,
        backend_verified=backend_verified, host_verified=host_verified,
        compatibility_verified=compatibility_verified,
    )
    raise WaitingForProvider(cp, f"Vercel Dashboards are waiting: {_summary(data, requested_kinds)}.")
