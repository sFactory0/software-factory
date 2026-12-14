"""Launch and terminate Docker Cloud Development Sandboxes (ADR 0210).

The sandbox starts from the same published environment image as Modal and OpenShell,
runs its ``/sandbox`` home as uid 1000, and starts T3 Code with the shared
``openshell-startup.sh``. Every later Docker call uses the resource name the create
response reported: ``displayName`` is only a label.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Mapping
from uuid import uuid4

from sandbox import core
from sandbox.config import TIMEOUT_SECS
from sandbox.core import LaunchRequest, LaunchResponse
from sandbox.github_app import GitHubAppError, issue_for_launch, revoke_launch
from sandbox.host_config import sandbox_limits
from sandbox.openshell._launch_store import redact
from ._registry import RegistryError, published_digest

from . import _control, _providers, _startup
from ._client import DockerClient
from ._errors import DockerCancelled, DockerError
from ._launch_request import (
    default_name as _default_name,
    image_repository as _image_repository,
    image_tag as _image_tag,
    provider_environment as _provider_environment,
    repository as _repository,
    sandbox_name as _sandbox_name,
    workstation_context as _workstation_context,
)
from ._launch_store import LaunchRecorder

T3_PORT = _startup.T3_PORT
# Docker deletes the sandbox at its 24-hour deadline without Factory involvement, so an
# orderly save-back may never happen. The lease must outlive every possible sandbox: if
# Docker auto-deletes first, the Codex/Claude Sign-in stays unavailable until an operator
# recovers or reauthenticates it. It must never silently return to the pool and be reused
# with unknown rotations.
DOCKER_LEASE_TTL_SECONDS = 7 * 24 * 60 * 60


@dataclass
class DockerRunning:
    """The launch result shape the rest of the app reads (`response`)."""

    response: LaunchResponse
    sandbox: dict[str, Any]

    def __iter__(self):
        return iter((self, self.response))


class _Recorder:
    """The recorder interface when a launch is not tracked by the Dashboard."""

    def __init__(self, log_cb=None) -> None:
        self._log_cb = log_cb

    def log(self, line: str) -> None:
        if self._log_cb:
            self._log_cb(redact(line))

    def phase(self, phase: str, label: str, *, transport: str | None = None) -> None:
        self.log(label)

    def sandbox_id(self, sandbox_id: str) -> None:
        return None

    def sandbox(self, name: str, port: int | None = None, *, sandbox_id: str | None = None) -> None:
        return None

    def provider_leases(self, leases: list[dict[str, Any]]) -> None:
        return None

    def succeed(self, response: Any) -> None:
        return None

    def fail(self, detail: str) -> None:
        return None

    def cancelled(self, detail: str = "Launch cancelled.") -> None:
        return None

    def cleanup_pending(self, detail: str) -> None:
        return None


def _client() -> DockerClient:
    from ._auth import token_source

    return DockerClient(token_source())


def _check(control: _control.LaunchControl) -> None:
    if control.cancelled.is_set():
        raise DockerCancelled


def _published_digest(repository: str, tag: str) -> str:
    """The digest of the published environment image; a launch refuses rather than building it."""
    try:
        digest = published_digest(repository, tag)
    except RegistryError as exc:
        raise DockerError(
            f"The Development Sandbox environment image could not be checked on GHCR. {exc} Retry shortly."
        ) from None
    if digest is None:
        raise DockerError(
            "The Development Sandbox environment image for this Factory revision is not published on GHCR. "
            "Run the Development Sandbox Environment Image workflow for this revision, make its package public, "
            f"then retry. A launch never builds it ({repository}:{tag})."
        )
    return digest


def _handle(resource: Mapping[str, Any]) -> str:
    """The immutable Docker resource name every later call must use."""
    for key in ("name", "uid"):
        value = str(resource.get(key) or "").strip()
        if value:
            return value
    raise DockerError("Docker Cloud did not report the sandbox resource name.")


def _uid(resource: Mapping[str, Any], handle: str) -> str:
    """The immutable id behind ``sandboxes/<uid>``; the display name is never an id."""
    value = str(resource.get("uid") or "").strip()
    if value:
        return value
    uid = DockerClient._uid(handle)
    if not uid:
        raise DockerError("Docker Cloud did not report the sandbox id.")
    return uid


def _expires_at(resource: Mapping[str, Any] | None) -> str:
    for source in (
        (resource or {}).get("effectiveFeatures"),
        ((resource or {}).get("core") or {}).get("effectiveFeatures"),
    ):
        if not isinstance(source, Mapping):
            continue
        timeouts = source.get("timeouts")
        value = timeouts.get("expiresAt") if isinstance(timeouts, Mapping) else None
        if isinstance(value, str) and value.strip():
            return value.strip()
    return (datetime.now(UTC) + timedelta(seconds=TIMEOUT_SECS)).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _port_url(port: Mapping[str, Any]) -> str:
    url = str(port.get("url") or "").strip()
    if not url:
        inner = port.get("port")
        url = str(inner.get("url") or "").strip() if isinstance(inner, Mapping) else ""
    if not url.startswith("http"):
        raise DockerError("Docker Cloud did not publish a reachable T3 Code URL.")
    return url.rstrip("/")


def _repository_access(repository: str | None, sandbox_id: str, recorder) -> dict[str, str]:
    """Issue this launch's one-repository capability, or fail closed when it cannot be issued."""
    try:
        env = issue_for_launch(repository, sandbox_id)
    except GitHubAppError as exc:
        raise DockerError(str(exc)) from None
    if env:
        recorder.log("factory: GitHub access is scoped to this launch and repository")
    return env


def _revoke_access(sandbox_id: str, recorder=None) -> None:
    """Disable the launch capability and its tokens; a GitHub failure stays visible."""
    try:
        result = revoke_launch(sandbox_id)
    except Exception as exc:  # noqa: BLE001 - cleanup must never hide the launch error
        result = {"pending": 1, "error": str(exc)}
    if result.get("error") and recorder is not None:
        recorder.log(f"factory: {result['error']}")


def launch(
    req: LaunchRequest,
    *,
    store,
    client=None,
    log_cb=None,
    launch_id: str | None = None,
    recorder: LaunchRecorder | _Recorder | None = None,
    control: _control.LaunchControl | None = None,
    defer_success: bool = False,
) -> DockerRunning:
    """Run one tracked Docker Cloud launch with live logs and a cancel path."""
    core.validate_launch_request(req)
    if req.from_snapshot:
        raise DockerError("Docker Cloud does not support filesystem snapshots in the initial scope.")
    launch_id = launch_id or uuid4().hex
    control = control or _control.register(launch_id)
    recorder = recorder or _Recorder(log_cb)
    client = client or _client()
    _check(control)
    sandbox: str | None = None
    display_name: str | None = None
    response_id: str | None = None
    created = False
    staged = False
    provider_plan: _providers.ProviderPlan | None = None
    provider_leases: list[Any] = []
    leases_recorded = False
    repository_name: str | None = None
    try:
        repository = _repository(req)
        repository_name = repository.full_name if repository is not None else None
        base = (req.name or _default_name(repository) or "sandbox").strip()
        display_name = _sandbox_name(base)
        recorder.phase("image", "Checking the published development sandbox environment image")
        image_repository, image_tag = _image_repository(), _image_tag(req)
        digest = _published_digest(image_repository, image_tag)
        _check(control)
        recorder.phase("create", "Creating the Docker Cloud sandbox")
        labels = {"factory": "software-factory", "backend": "docker"}
        if repository_name:
            labels["repository"] = repository_name
        limits = sandbox_limits("docker-cloud")
        created_resource = client.create_sandbox(
            display_name=display_name,
            image_ref=f"{image_repository}@{digest}",
            timeout_seconds=TIMEOUT_SECS,
            labels=labels,
            idempotency_key=launch_id,
            cpus=limits.cpu,
            memory_mib=limits.memory_mib,
        )
        sandbox = _handle(created_resource)
        created = True
        # Docker's displayName is only a label. The Factory id carries the immutable uid
        # so termination can recover the handle without a display-name lookup.
        response_id = f"docker-{_uid(created_resource, sandbox)}"
        recorder.sandbox_id(response_id)
        recorder.sandbox(display_name, sandbox_id=response_id)
        recorder.log(f"factory: Docker Cloud sandbox {sandbox} created")
        _check(control)
        recorder.phase("boot", "Waiting for the Docker Cloud sandbox to run")
        running_resource = client.wait_running(sandbox, on_status=recorder.log)
        _check(control)
        recorder.phase("port", f"Publishing T3 Code on port {T3_PORT}")
        t3_url = _port_url(client.create_port(sandbox, T3_PORT))
        leases = _providers.claim_host_signins(
            store, response_id, DOCKER_LEASE_TTL_SECONDS, log=recorder.log
        )
        provider_leases = leases
        recorder.provider_leases(_providers.attachment_records(leases))
        leases_recorded = True
        access_env = _repository_access(repository_name, response_id, recorder)
        provider_env = _provider_environment(repository, recorder.log)
        provider_access = _providers.attachments_for(provider_env, leases)
        context = _workstation_context(
            req, display_name, repository_name,
            repository_access=bool(access_env), provider_access=provider_access,
        )
        provider_plan = _providers.build_plan(
            store=store, owner=response_id, ttl_seconds=DOCKER_LEASE_TTL_SECONDS,
            provider_env=provider_env, workstation=context, leases=leases, log=recorder.log,
        )
        _check(control)
        startup_env = _startup.startup_environment(
            context, req, repository_name, t3_url,
            access_env=access_env, provider_env=provider_plan.env,
        )
        if provider_plan.waits_for_staging:
            # The startup script waits for /sandbox/.factory-providers-ready before it starts
            # T3, so staging must complete before the script begins.
            recorder.phase("providers", "Staging Provider credentials")
            _providers.stage_signins(client, sandbox, provider_plan, log=recorder.log)
            staged = True
        recorder.phase("startup", "Starting T3 Code inside the sandbox")
        _startup.start(client, sandbox, startup_env)
        recorder.phase("ready", "Waiting for T3 Code to become ready")
        _startup.wait_ready(client, sandbox, recorder, control)
        _check(control)
        _startup.publish_url(client, sandbox, t3_url, recorder)
        recorder.phase("pair", "Minting the T3 Pairing URL")
        pairing_url = _startup.pairing(client, sandbox, t3_url, recorder, control)
        _check(control)
        response = LaunchResponse(
            sandbox_id=response_id,
            app_name=req.name or base or "sandbox",
            sandbox_name=display_name,
            backend="docker",
            t3_url=t3_url,
            t3_port=T3_PORT,
            t3_pair_url=pairing_url,
            providers=provider_plan.access(),
            provider_leases=_providers.attachment_records(provider_plan.leases),
            expires_at=_expires_at(running_resource or created_resource),
            cloudflare_enabled=False,
            is_vm=False,
        )
        if not defer_success:
            recorder.succeed(response)
        return DockerRunning(response=response, sandbox=created_resource)
    except DockerCancelled:
        # The cancel service owns the terminal state and cleanup. If the sandbox appeared
        # after the cancel service's 30-second wait ended, remove it here so a cancellation
        # cannot leak a Docker resource. A deletion the cancel service already performed is
        # idempotent. A cancellation before the leases are persisted releases them here,
        # because no record names them yet.
        if created and sandbox:
            try:
                client.delete_sandbox(sandbox)
            except Exception:  # noqa: BLE001 - the cancel service may have removed it already
                pass
        if not leases_recorded:
            _providers.release_host_signins(provider_leases)
        raise
    except Exception as exc:
        if control.cancelled.is_set():
            raise DockerCancelled from None
        recorder.fail(str(exc))
        leases = provider_plan.leases if provider_plan is not None else provider_leases
        if created and sandbox:
            save_result = {"saved": [], "held": []}
            if staged:
                try:
                    save_result = _providers.save_signins(
                        client, sandbox, leases, release=False, log=recorder.log
                    )
                except Exception:  # noqa: BLE001 - keep the reservation if the read failed
                    _providers.hold_all(leases)
            try:
                client.delete_sandbox(sandbox)
            except Exception:  # noqa: BLE001 - the sandbox may be gone; keep every lease reserved
                _providers.hold_all(leases)
            else:
                if staged:
                    _providers.release_saved(leases, save_result["saved"], save_result["held"])
                else:
                    # Credentials never reached the sandbox, so no rotation can have happened.
                    _providers.release_host_signins(leases)
        else:
            _providers.release_host_signins(leases)
        if response_id:
            _revoke_access(response_id, recorder)
        raise
    finally:
        _control.unregister(launch_id)


def _reattach_signins(store, record, log) -> list[Any]:
    """Rebuild the leases recorded at launch without storing the reservation token."""
    service = _providers.host_signin_service(store)
    owner = getattr(record, "sandbox_id", "") or ""
    if service is None or not owner:
        return []
    leases: list[Any] = []
    for entry in getattr(record, "provider_leases", None) or []:
        if not isinstance(entry, dict) or not entry.get("sign_in_id"):
            continue
        try:
            leases.append(service.claim(str(entry["sign_in_id"]), owner, DOCKER_LEASE_TTL_SECONDS))
        except Exception as exc:  # noqa: BLE001 - termination must still remove the sandbox
            log(f"factory: {entry.get('provider', 'Provider')} Sign-in could not be reattached for save-back ({exc})")
    return leases


def _record_handle(record) -> str | None:
    """The Docker uid for a record; the display name is never an operational handle.

    An older record may have stored the Docker resource name itself as ``sandbox_name``.
    """
    sandbox_id = getattr(record, "sandbox_id", "") or ""
    if sandbox_id.startswith("docker-"):
        uid = sandbox_id.removeprefix("docker-").strip()
        if uid:
            return uid
    name = getattr(record, "sandbox_name", None) or ""
    if name.startswith("sandboxes/"):
        return name
    return None


def terminate(record, *, store, client=None) -> dict[str, Any]:
    """Delete one Docker Cloud sandbox named by its record and save Provider changes back."""
    client = client or _client()
    sandbox_id = getattr(record, "sandbox_id", "") or ""
    handle = _record_handle(record)
    if not handle:
        leases = _reattach_signins(store, record, lambda _: None)
        _providers.release_host_signins(leases)
        _revoke_access(sandbox_id or "docker-")
        raise DockerError("The Docker sandbox resource name is missing from its record.")
    warnings: list[str] = []
    providers = {"saved": [], "held": []}
    leases = _reattach_signins(store, record, warnings.append)
    if leases:
        try:
            providers = _providers.save_signins(client, handle, leases, release=False, log=warnings.append)
        except Exception:  # noqa: BLE001 - keep the reservation if the read failed
            _providers.hold_all(leases)
    try:
        client.delete_sandbox(handle)
    except Exception:
        _providers.hold_all(leases)
        raise
    finally:
        _revoke_access(sandbox_id or f"docker-{handle}")
    _providers.release_saved(leases, providers["saved"], providers["held"])
    result: dict[str, Any] = {
        "sandbox_id": sandbox_id or f"docker-{handle}",
        "terminated": True,
        "providers": providers,
    }
    if warnings:
        result["provider_warnings"] = warnings
    return result
