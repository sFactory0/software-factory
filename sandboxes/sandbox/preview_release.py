"""Deploy Preview Factory's saved steps, Vercel Preview calls, and web retirement (ADR 0212; issue #765).

The staging job releases the Factory Dashboard's Preview environment in saved steps: the Preview role and commit
writes, `vercel deploy --environment=preview`, and `vercel alias set` to the Preview alias
sf-factory-preview.vercel.app. The Vercel connection lives in the Factory Backend's factory.db, so the Vercel steps
run there through the authenticated host API (ADR 0200), as the production dashboard release does. This module holds
the job's state, its checkpoint, the HTTP platform, and the Factory Host steps that retire the Preview web container.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
import shlex
import subprocess
import time
from typing import Any, Protocol
from urllib.parse import quote, urlsplit

import httpx
from pydantic import BaseModel

from sandbox._dashboard_env import (
    DEFAULT_STAGING_APP_SLUG,
    DEFAULT_STAGING_CONTAINER,
    DEFAULT_STAGING_REMOTE_DIR,
    DEFAULT_STAGING_SUBDOMAIN,
    PREVIEW_DASHBOARD_ORIGIN,
)
from sandbox.backend_addresses import staging_backend_origin
from sandbox.app_deploy._caddy import ensure_app_caddy_route
from sandbox.caddy_wildcard import render_dashboard_split_route, resolve_apps_base_domain
from sandbox.deployments._progress import WaitingCheckpoint
from sandbox.deployments._source import source_archive
from sandbox.host_api import (
    DEFAULT_HOST_API_LABEL,
    PREVIEW_API_LABEL,
    render_preview_api_route,
    validate_host_api_origin,
)
from sandbox.infra_deploy import VpsSshConfig, build_ssh_cmd
from sandbox.vercel._alias import AliasResult

PROJECT_KEY = "FACTORY_DASHBOARD_VERCEL_PROJECT_ID"
PREVIEW_ENVIRONMENT = "preview"
_EXPLICIT_ORIGIN_NAMES = ("FACTORY_HOST_API_ORIGIN", "HOST_API_ORIGIN")
_FAILED_STATES = frozenset({"ERROR", "CANCELED", "CANCELLED"})


class PreviewState(BaseModel):
    """What the Preview job has already completed. Each step is saved before the next starts, so a Refresh resumes."""

    backend_verified: bool = False
    deployment_id: str | None = None
    deployment_url: str | None = None
    deployment_state: str | None = None
    release_ready: bool = False
    alias: dict[str, Any] | None = None
    verified: bool = False
    web_retired: bool = False


@dataclass(frozen=True)
class PreviewRelease:
    """The deployment the Factory Backend reported for one Preview upload."""

    deployment_id: str
    url: str | None
    state: str | None


class PreviewPlatform(Protocol):
    """The Vercel operations the job needs. Tests substitute fakes; production uses HostPreviewPlatform."""

    def release(self, commit: str) -> PreviewRelease: ...

    def deployment_state(self, deployment_id: str) -> str: ...

    def alias(self, deployment_url: str) -> AliasResult: ...


def preview_api_host_origin(base_domain: str) -> str:
    """The Preview backend's host API origin, https://preview-api.<APPS_BASE_DOMAIN> (ADR 0184; #773)."""
    return f"https://{PREVIEW_API_LABEL}.{base_domain}"


def preview_api_origin(values: Mapping[str, str], domain: str) -> str:
    """The origin the Preview Vercel steps call (#779). It is never the generic host API, which is Production.

    An explicit FACTORY_HOST_API_ORIGIN or HOST_API_ORIGIN in the Preview configuration is used unless it names the
    Production host API, api.<APPS_BASE_DOMAIN>. Without one, the Preview backend's host API origin
    (preview-api.<APPS_BASE_DOMAIN>) is used.
    """
    try:
        base = resolve_apps_base_domain(domain or None, dotenv=dict(values))
    except ValueError as exc:
        raise RuntimeError(f"The Preview origin cannot be determined: {exc}") from exc
    explicit = ""
    for name in _EXPLICIT_ORIGIN_NAMES:
        explicit = str(values.get(name) or "").strip()
        if explicit:
            break
    origin = validate_host_api_origin(explicit or preview_api_host_origin(base))
    production_host = f"{DEFAULT_HOST_API_LABEL}.{base}"
    if urlsplit(origin).hostname == production_host:
        raise RuntimeError(f"The Preview origin must not be the Production host API origin ({production_host}).")
    return origin


def _detail(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        body = None
    if isinstance(body, dict):
        value = body.get("detail") or body.get("error") or body.get("message")
        if isinstance(value, str) and value.strip():
            return value.strip()[:400]
    return (response.text or "").strip()[:400] or f"HTTP {response.status_code}"


def preview_basic_auth(values: Mapping[str, str]) -> tuple[str, str]:
    """The Basic Auth pair the Preview Factory is checked and written with: its own STAGING_WEB_UI_* pair, only.

    The shared WEB_UI_* pair is never a fallback (ADR 0212, decision 7; operator decision 2 of #765). A missing or half
    pair raises before any Preview step runs, so the Preview backend cannot be written with the shared Factory pair.
    """
    username = str(values.get("STAGING_WEB_UI_USERNAME") or "")
    password = str(values.get("STAGING_WEB_UI_PASSWORD") or "")
    if not username or not password:
        raise RuntimeError(
            "The Preview Factory needs STAGING_WEB_UI_USERNAME and STAGING_WEB_UI_PASSWORD in the Deployment Backend "
            "configuration; the shared Factory pair is not used for Preview. Refresh the configuration with both set."
        )
    return (username, password)


def staging_route_snippet(fqdn: str, backend: str, base_domain: str, *, web_upstream: str | None) -> str:
    """The managed snippet for the staging host: its browser route, then the Preview API host (ADR 0184).

    While the Preview web container runs, browser pages proxy to web_upstream. After retirement web_upstream is None and
    browser pages redirect to the Preview origin. The Preview API host rides in both forms, so no write drops it.
    """
    if web_upstream is None:
        browser = render_dashboard_split_route(fqdn, backend, None, browser_redirect_origin=PREVIEW_DASHBOARD_ORIGIN)
    else:
        browser = render_dashboard_split_route(fqdn, backend, web_upstream)
    return browser + "\n" + render_preview_api_route(base_domain, upstream=_preview_api_upstream(backend))


def _preview_api_upstream(backend: str) -> str:
    """The Preview API host's upstream for the Preview backend origin the browser route proxies to.

    An http origin with an explicit port keeps the host:port form the snippet has always rendered, so the default route
    is byte-identical. Any other origin, https or http without a port, passes through whole, so the API host uses the
    same scheme as the browser route.
    """
    parts = urlsplit(backend)
    if parts.scheme == "http" and parts.port is not None:
        return backend.removeprefix("http://")
    return backend


class HostPreviewPlatform:
    """The Preview Vercel steps, run by the Factory Backend that holds the connection, through the host API."""

    def __init__(
        self, values: Mapping[str, str], domain: str, *,
        request: Callable[..., httpx.Response] | None = None,
        archive: Callable[[str], bytes] | None = None,
    ):
        self.origin = preview_api_origin(values, domain)
        self.auth = preview_basic_auth(values)
        self.request = request or httpx.request
        # The pinned commit's archive, which the Preview backend exports before it uploads (issue #782).
        self.archive = archive if archive is not None else (lambda commit: source_archive(commit, values))

    def _upload(self, commit: str) -> None:
        response = self.request(
            "PUT",
            f"{self.origin}/api/vercel/source/{commit}",
            auth=self.auth,
            content=self.archive(commit),
            headers={"Content-Type": "application/x-tar"},
            timeout=600,
        )
        if response.status_code >= 400:
            raise RuntimeError(f"Preview step source upload failed (HTTP {response.status_code}): {_detail(response)}")

    def _call(self, method: str, path: str, *, timeout: float, json: dict[str, Any] | None = None) -> dict[str, Any]:
        response = self.request(method, f"{self.origin}{path}", auth=self.auth, json=json, timeout=timeout)
        if response.status_code >= 400:
            raise RuntimeError(f"Preview step {path} failed (HTTP {response.status_code}): {_detail(response)}")
        body = response.json()
        if not isinstance(body, dict):
            raise RuntimeError(f"Preview step {path} returned no JSON object.")
        return body

    def release(self, commit: str) -> PreviewRelease:
        self._upload(commit)
        body = self._call("POST", "/api/vercel/preview/release", timeout=900, json={"commit": commit})
        deployment_id = str(body.get("deployment_id") or "").strip()
        if not deployment_id:
            raise RuntimeError("The Factory Backend did not record a Vercel Preview deployment.")
        url = body.get("url")
        state = body.get("state")
        return PreviewRelease(deployment_id=deployment_id, url=str(url) if url else None, state=str(state) if state else None)

    def deployment_state(self, deployment_id: str) -> str:
        body = self._call("GET", f"/api/vercel/preview/deployments/{quote(deployment_id, safe='')}", timeout=60)
        return str(body.get("state") or "UNKNOWN").upper()

    def alias(self, deployment_url: str) -> AliasResult:
        body = self._call("POST", "/api/vercel/preview/alias", timeout=330, json={"url": deployment_url})
        # A reply without a known state is treated as uncertain, so the job stops rather than retiring the web.
        return AliasResult(
            alias=str(body.get("alias") or ""),
            deployment=str(body.get("deployment") or ""),
            state=str(body.get("state") or "uncertain"),
            detail=str(body["detail"]) if body.get("detail") else None,
        )


def failed_deployment_state(state: str) -> bool:
    """True when Vercel reports that a Preview build ended without serving a deployment."""
    return state.upper() in _FAILED_STATES


def preview_checkpoint(*, commit: str, state: PreviewState, provider_state: str, message: str | None = None) -> WaitingCheckpoint:
    """The durable wait for a Preview step that needs an explicit Refresh deployment status (ADR 0200)."""
    ids = {PREVIEW_ENVIRONMENT: state.deployment_id} if state.deployment_id else {}
    states = {PREVIEW_ENVIRONMENT: state.deployment_state} if ids and state.deployment_state else {}
    return WaitingCheckpoint.create(
        wait_kind="deployment", kind="staging", stack=PREVIEW_ENVIRONMENT, commit=commit,
        deployment_ids=ids, deployment_commits={PREVIEW_ENVIRONMENT: commit} if ids else {},
        deployment_states=states, backend_verified=state.backend_verified,
        provider_state=provider_state, error=message,
    )


def retire_preview_web(vps_config: VpsSshConfig, base_domain: str, *, backend_origin: str | None = None) -> None:
    """Retire the Preview host web container after its Vercel alias is verified (ADR 0212, decision 7; issue #774).

    The staging route stops proxying browser pages first: they redirect to the Preview origin with the same path, and
    the backend keeps /api/ and the CLI paths. Only then is the container removed, so the route never points at a
    missing container. The compose file no longer defines the service, and the backend deploy starts only its own
    service, so no later deploy brings the container back.
    """
    target = VpsSshConfig(
        host=vps_config.host, user=vps_config.user, port=vps_config.port,
        key_path=vps_config.key_path, remote_dir=DEFAULT_STAGING_REMOTE_DIR,
    )
    fqdn = f"{DEFAULT_STAGING_SUBDOMAIN}.{base_domain}"
    backend = backend_origin or staging_backend_origin()
    # The whole managed snippet is written, Preview API host included: a browser-only route drops preview-api (#765).
    route = staging_route_snippet(fqdn, backend, base_domain, web_upstream=None)
    route_ok, route_msg = ensure_app_caddy_route(
        target, DEFAULT_STAGING_APP_SLUG, fqdn, backend,
        base_domain=base_domain, route_content=route, bootstrap_wildcard=False,
    )
    if not route_ok:
        raise RuntimeError(f"Could not redirect browser pages on {fqdn} to the Preview origin: {route_msg}")
    name = shlex.quote(DEFAULT_STAGING_CONTAINER)
    present = shlex.quote(f"name=^{DEFAULT_STAGING_CONTAINER}$")
    script = (
        f"docker rm -f {name} >/dev/null 2>&1 || true; "
        f"if docker ps -aq --filter {present} | grep -q .; then echo WEB_STILL_PRESENT; exit 1; fi; "
        "echo PREVIEW_WEB_RETIRED"
    )
    result = subprocess.run(build_ssh_cmd(target, script), check=False, capture_output=True, text=True)
    if result.returncode != 0 or "PREVIEW_WEB_RETIRED" not in (result.stdout or ""):
        detail = (result.stderr or result.stdout or "").strip()[-300:]
        raise RuntimeError(f"Could not retire {DEFAULT_STAGING_CONTAINER}: {detail or 'no output'}")


def verify_preview_backend(
    base_domain: str,
    username: str,
    password: str,
    *,
    timeout: int = 120,
    log_cb: Callable[[str], None] | None = None,
) -> None:
    """Waits for the Preview backend to answer on its API origin and route usage traffic (ADR 0184).

    The host web container is not consulted: the Preview browser is the Vercel environment, verified at its own origin.
    """
    from sandbox.deployments._usage_canary import UsageIngressError, verify_public_usage

    origin = preview_api_host_origin(base_domain)
    auth = (username, password)
    deadline = time.monotonic() + timeout
    last_error = "no response"
    while time.monotonic() < deadline:
        try:
            backend = httpx.get(f"{origin}/health", auth=auth, timeout=10, follow_redirects=False)
            backend.raise_for_status()
            verify_public_usage(origin, auth, timeout=15)
            if log_cb:
                log_cb(f"   ✓ Preview backend health and /api/t3-usage/* routing verified at {origin}")
            return
        except (httpx.HTTPError, ValueError, RuntimeError, UsageIngressError) as exc:
            last_error = str(exc)
            time.sleep(3)
    raise RuntimeError(f"Preview backend did not become healthy at {origin}: {last_error}")
