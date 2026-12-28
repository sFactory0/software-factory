"""Runs sandbox launches and snapshot captures and turns every failure into an HTTP error.

Private module beside the route modules (`web.py`, `_host_routes.py`). Its
interface is two functions that either return the response model or raise
`fastapi.HTTPException`, so each route stays a thin adapter and one failure class
maps to one status code and one `detail` on every surface (ADR 0118).

Dependencies are resolved at call time through their defining modules
(`launcher.launch_sandbox`, `snapshots.capture_sandbox_snapshot`,
`profiles.get_client_for_profile`). Tests patch those definition sites; this
module must never hold a from-import reference to them.
"""

from __future__ import annotations

from dataclasses import dataclass
import logging
from typing import Any, Callable

from fastapi import HTTPException, status
import modal

from sandbox import launcher, profiles, snapshots
from sandbox.config import DEFAULT_SNAPSHOT_TIMEOUT
from sandbox.docker._errors import DockerAuthError, DockerError, DockerUnavailable
from sandbox.github_app._client import GitHubAppError
from sandbox.core import LaunchRequest, LaunchResponse, SnapshotResponse
from sandbox.launch_options import (
    SandboxLaunchConfiguration,
    SnapshotFrozenError,
    resolve_snapshot_launch_request,
)
from sandbox.sign_ins import SelectedAccountUnavailable

logger = logging.getLogger(__name__)

# The launcher signals missing Factory Host credential files with a plain
# FileNotFoundError, so the message text is the only discriminator (ADR 0118).
_CREDENTIAL_MARKERS = ("credentials", "github-orgs", "gh_token")


def launch(
    req: LaunchRequest,
    *,
    profile: str | None = None,
    log_cb: Callable[[str], None] | None = None,
    origin: str = "sandboxes",
) -> LaunchResponse:
    """Launches a sandbox, records its Sandbox Features, and returns its connection metadata.

    `origin` names the surface that launched it (`sandboxes`, `snapshot` or `cli`).
    A failure to record leaves the running sandbox intact, reports the failure, and blocks
    later snapshot capture (ADR 0121, ADR 0166).

    When `profile` names a Modal Profile, its client is resolved first and the
    sandbox is created under it. An explicit `req.profile` without `profile` is
    left to the launcher; an unnamed launch resolves the configured active Modal
    Profile and refuses an unusable one. Raises HTTPException with status 400 for
    an invalid profile or launch options, 404 for a missing file, 409 for an
    existing sandbox, or 500 for missing Factory Backend credentials and other
    failures.
    """
    client = None if req.backend in {"openshell", "docker"} else _launch_client(req, profile)
    source_config: SandboxLaunchConfiguration | None = None
    if req.from_snapshot:
        try:
            req, source_config = resolve_snapshot_launch_request(req)
        except Exception as exc:
            raise _launch_failure(exc) from exc
    try:
        _, response = launcher.launch_sandbox(req, client=client, log_cb=log_cb)
    except Exception as exc:
        raise _launch_failure(exc) from exc
    _record_features(
        req, response, profile=None if req.backend in {"openshell", "docker"} else profile,
        origin=origin, source_config=source_config, log_cb=log_cb,
    )
    return response


def capture_snapshot(
    sandbox_id: str,
    *,
    ttl_days: int = 30,
    terminate: bool = False,
    name: str = "",
    profile: str | None = None,
    timeout: int = DEFAULT_SNAPSHOT_TIMEOUT,
) -> SnapshotResponse:
    """Captures a filesystem snapshot of a running sandbox and records it.

    Without a `profile`, capture uses the configured active Modal Profile (the
    environment client only when none is configured) and refuses an unusable active
    profile. Both HTTP routes refuse `terminate` for a sandbox owned by another
    profile before capture. Raises HTTPException with status 409 when the sandbox
    lacks a complete launch configuration or termination is refused, or 500 for
    any other capture failure.
    """
    try:
        result = snapshots.capture_sandbox_snapshot(
            sandbox_id=sandbox_id,
            ttl_days=ttl_days,
            terminate=terminate,
            name=name,
            profile=profile,
            timeout=timeout,
            echo=False,
            refuse_owner_termination=True,
        )
        return result.to_response()
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except Exception as exc:
        logger.error("Failed to capture snapshot for %s: %s", sandbox_id, exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Snapshot capture failed: {exc}",
        ) from exc


def _record_features(
    req: LaunchRequest,
    response: LaunchResponse,
    *,
    profile: str | None,
    origin: str,
    source_config: SandboxLaunchConfiguration | None = None,
    log_cb: Callable[[str], None] | None = None,
) -> None:
    try:
        from sandbox.apps._features import features_from_launch
        from sandbox.apps._store import get_default_store

        features = features_from_launch(
            req,
            response,
            origin=origin,
            profile=profile,
            source_config=source_config,
        )
        get_default_store().record_sandbox_features(features)
    except Exception as exc:
        logger.exception("Could not record Sandbox Features for %s; snapshot capture will be blocked", response.sandbox_id)
        warning = (
            "Sandbox launched and is running, but its launch configuration could not be saved "
            f"({exc}). Snapshot capture is blocked for this sandbox; relaunch to enable snapshots."
        )
        response.launch_config_recorded = False
        response.launch_config_warning = warning
        if log_cb is not None:
            try:
                log_cb(f"⚠️ {warning}")
            except Exception:
                pass


def _launch_client(req: LaunchRequest, profile: str | None) -> modal.Client | None:
    """An explicit route profile resolves here; the request's named profile stays with the launcher."""
    if profile:
        return _resolve_client(profile)
    if req.profile:
        return None
    return _resolve_client(None)


def _resolve_client(profile: str | None) -> modal.Client:
    try:
        return profiles.get_client_for_profile(profile)
    except Exception as exc:
        detail = f"Invalid profile '{profile}': {exc}" if profile else f"Invalid active profile: {exc}"
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=detail,
        ) from exc


@dataclass(frozen=True)
class FailureRule:
    """One row of the failure table: which exceptions it matches, the status, and the message rule.

    `markers`, when set, narrows `exc_type` to messages containing one of them (case-insensitive).
    `detail` and `log` are templates over `{message}`, the exception's `str()`. `body`, when set, builds a
    structured `detail` from the exception instead of the `detail` template.
    """

    exc_type: type[Exception]
    status: int
    detail: str = "{message}"
    log: str | None = None
    markers: tuple[str, ...] | None = None
    body: Callable[[Any], dict[str, Any]] | None = None

    def matches(self, exc: Exception) -> bool:
        if not isinstance(exc, self.exc_type):
            return False
        if self.markers is None:
            return True
        lowered = str(exc).lower()
        return any(marker in lowered for marker in self.markers)


def _sign_in_unavailable_body(exc: SelectedAccountUnavailable) -> dict[str, Any]:
    """The 409 body when a selected account cannot be leased; the launch created nothing (ADR 0214)."""
    return exc.detail()


# Ordered: the first matching row wins.
_LAUNCH_FAILURE_RULES: tuple[FailureRule, ...] = (
    FailureRule(SnapshotFrozenError, status.HTTP_409_CONFLICT),
    FailureRule(SelectedAccountUnavailable, status.HTTP_409_CONFLICT, body=_sign_in_unavailable_body),
    FailureRule(
        DockerAuthError,
        status.HTTP_401_UNAUTHORIZED,
        detail="Docker Cloud access is unavailable: {message}",
        log="Docker Cloud access is unavailable: {message}",
    ),
    FailureRule(
        DockerUnavailable,
        status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="Docker Cloud is unavailable: {message}",
        log="Docker Cloud is unavailable: {message}",
    ),
    FailureRule(DockerError, status.HTTP_400_BAD_REQUEST),
    FailureRule(
        GitHubAppError,
        status.HTTP_409_CONFLICT,
        detail="{message}",
        log="GitHub Organization Connection error: {message}",
    ),
    FailureRule(ValueError, status.HTTP_400_BAD_REQUEST),
    FailureRule(
        FileNotFoundError,
        status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail="Factory Backend missing credentials: {message}. Ensure GH_TOKEN is present in .env and redeploy.",
        log="Factory Backend missing credentials: {message}",
        markers=_CREDENTIAL_MARKERS,
    ),
    FailureRule(FileNotFoundError, status.HTTP_404_NOT_FOUND),
    FailureRule(modal.exception.AlreadyExistsError, status.HTTP_409_CONFLICT, detail="Sandbox already exists: {message}"),
    FailureRule(
        Exception,
        status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail="Failed to launch sandbox: {message}",
        log="Failed to launch sandbox: {message}",
    ),
)


def validate_failure_rules(rules: tuple[FailureRule, ...]) -> None:
    """Raises ValueError unless the table is non-empty, every status is 4xx or 5xx, no matcher repeats, and the last row is the catch-all."""
    if not rules:
        raise ValueError("launch failure table is empty")
    matchers: set[tuple[type[Exception], tuple[str, ...] | None]] = set()
    for row in rules:
        if not isinstance(row.status, int) or not 400 <= row.status <= 599:
            raise ValueError(f"launch failure rule for {row.exc_type.__name__} has status {row.status}, not 400-599")
        key = (row.exc_type, row.markers)
        if key in matchers:
            raise ValueError(f"duplicate launch failure matcher: {row.exc_type.__name__} markers={row.markers}")
        matchers.add(key)
    last = rules[-1]
    if last.exc_type is not Exception or last.markers is not None:
        raise ValueError("the last launch failure rule must be the catch-all Exception row")


def _launch_failure(exc: Exception) -> HTTPException:
    message = str(exc)
    rule = next(row for row in _LAUNCH_FAILURE_RULES if row.matches(exc))
    if rule.log is not None:
        logger.error("%s", rule.log.format(message=message))
    detail = rule.body(exc) if rule.body is not None else rule.detail.format(message=message)
    return HTTPException(status_code=rule.status, detail=detail)


validate_failure_rules(_LAUNCH_FAILURE_RULES)
