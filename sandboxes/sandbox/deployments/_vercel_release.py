"""Release the two Vercel-hosted Factory dashboards as part of a dashboard deployment job.

The host fallback deploy has already replaced the Factory Backend and its host dashboard before this step
runs. The verified Factory Backend owns the Vercel connection and project IDs; this module asks its
authenticated host API to submit both Vercel deployments at the same pinned commit and waits for both
production domains to report that commit.
"""

from __future__ import annotations

from collections.abc import Callable
import time
from typing import Any

import httpx

from sandbox.host_api import resolve_host_api_origin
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


def _summary(data: dict[str, Any], kinds: list[str] | None = None) -> str:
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


def _failed_parts(data: dict[str, Any], kinds: list[str] | None = None) -> list[str]:
    deployments = data.get("deployments")
    if not isinstance(deployments, dict):
        return []
    return [
        f"{kind} {item.get('state')}"
        for kind, item in sorted(deployments.items())
        if (kinds is None or kind in kinds)
        and isinstance(item, dict) and str(item.get("state") or "").upper() in _FAILED_STATES
    ]


def _requested_complete(data: dict[str, Any], commit: str, kinds: list[str] | None) -> bool:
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


def release_vercel_dashboards(
    *,
    domain: str,
    values: dict[str, str],
    auth: tuple[str, str],
    commit: str,
    log: Callable[[str], None],
    kinds: list[str] | None = None,
    timeout: float = 900.0,
    poll_interval: float = 10.0,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    request: Callable[..., httpx.Response] | None = None,
    verify_usage: Callable[[str, tuple[str, str]], None] = verify_public_usage,
) -> dict[str, Any]:
    validate_commit(commit)
    api_origin = resolve_host_api_origin(domain, dotenv=values).rstrip("/")
    send = request or _default_request

    def call(method: str, path: str, *, timeout_seconds: float, json: dict[str, Any] | None = None) -> dict[str, Any]:
        response = send(
            method,
            f"{api_origin}{path}",
            auth=auth,
            json=json,
            timeout=timeout_seconds,
        )
        return _checked(response, f"{method} {path}")

    status = call("GET", "/api/vercel/dashboards", timeout_seconds=60)
    data = status.get("data") if isinstance(status.get("data"), dict) else None
    requested_kinds = list(kinds) if kinds is not None else None
    deployment_commits = data.get("deployment_commits") if isinstance(data, dict) and isinstance(data.get("deployment_commits"), dict) else {}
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
        log(f"Vercel dashboard release for {commit[:7]} is already submitted; waiting for readiness.")
    else:
        log(f"Releasing Vercel Dashboards at {commit[:7]}...")
        body: dict[str, Any] = {"commit": commit}
        if requested_kinds is not None:
            body["kinds"] = requested_kinds
        submitted = call(
            "POST", "/api/vercel/dashboards/deploy", timeout_seconds=600, json=body,
        )
        data = submitted.get("data") if isinstance(submitted.get("data"), dict) else None
        if not isinstance(data, dict) or data.get("commit") != commit:
            raise VercelReleaseError(
                f"The Factory Backend did not record a Vercel dashboard release for {commit[:7]}."
            )
        if requested_kinds is None:
            log("✓ Vercel dashboard deployments submitted for both projects.")
        else:
            log(f"✓ Vercel dashboard deployment submitted for {', '.join(requested_kinds)}.")

    deadline = clock() + timeout
    last_summary = None
    last_error: str | None = None
    while True:
        refresh_body = {"kinds": requested_kinds} if requested_kinds is not None else None
        status = call(
            "POST", "/api/vercel/dashboards/refresh", timeout_seconds=120, json=refresh_body,
        )
        data = status.get("data") if isinstance(status.get("data"), dict) else None
        current = data.get("commit") if isinstance(data, dict) else None
        if current != commit:
            last_error = f"The saved Vercel release is at {current or 'no commit'}, expected {commit}."
        elif isinstance(data, dict):
            failed = _failed_parts(data, requested_kinds)
            if failed:
                detail = status.get("error") or ", ".join(failed)
                raise VercelReleaseError(
                    f"Vercel Dashboard deployment failed for {commit[:7]}: {detail}."
                )
            summary = _summary(data, requested_kinds)
            if summary != last_summary:
                log(f"Vercel Dashboards: {summary}")
                last_summary = summary
            if _requested_complete(data, commit, requested_kinds):
                # The Vercel apex refuses /api/t3-usage/*; check the Factory Host API origin sandboxes use.
                verify_usage(api_origin, auth)
                log("✓ Vercel Dashboards are live at the pinned commit.")
                return data
            if status.get("error"):
                error = str(status["error"])
                if error != last_error:
                    log(f"Vercel dashboard check: {error}")
                last_error = error
        if clock() >= deadline:
            raise VercelReleaseError(
                f"Vercel Dashboards did not become ready for {commit[:7]} within {int(timeout)}s: "
                f"{last_error or 'deployments are still building'}"
            )
        sleep(poll_interval)
