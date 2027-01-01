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

import os

from sandbox import core
from sandbox.config import TIMEOUT_SECS, resolve_factory_credentials, resolve_factory_root
from sandbox.core import LaunchRequest, LaunchResponse
from sandbox.github_app import GitHubAppError, issue_for_launch, revoke_launch
from sandbox.host_config import docker_cloud_limits, factory_host_delivered, workstation_resources
from sandbox.openshell._launch_request import admin_launch_environment
from sandbox.sandbox_credentials import mint_launch_credential
from sandbox.openshell._launch_store import redact
from sandbox.sign_in_consumers import AccountLease, release_all
from sandbox.skills import SkillsError, launch_files, load_skills_for_launch
from sandbox.sign_ins import ProviderLeases
from shared.image._registry import RegistryError, published_digest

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
from ._launch_request import sign_in_selections

T3_PORT = _startup.T3_PORT
# Docker deletes the sandbox at its 24-hour deadline without Factory involvement, so an
# orderly save-back may never happen. The lease must outlive every possible sandbox: if
# Docker auto-deletes first, the Codex/Claude Sign-in stays unavailable until an operator
# recovers or reauthenticates it. It must never silently become reusable with unknown rotations.
DOCKER_LEASE_TTL_SECONDS = 7 * 24 * 60 * 60
CONSUMER_KIND = "docker_sandbox"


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
            "The Development Sandbox environment image could not be checked on Docker Hub "
            f"({repository}:{tag}). {exc} Retry shortly."
        ) from None
    if digest is None:
        raise DockerError(
            "The Development Sandbox environment image for this Factory revision is not published in the "
            f"public Docker Hub repository ({repository}:{tag}). Run the Development Sandbox Environment Image "
            "workflow for this revision, make its repository public, then retry. A launch never builds it."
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
        env = issue_for_launch(repository, sandbox_id, backend="docker")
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
    stage_attempted = False
    provider_plan: _providers.ProviderPlan | None = None
    leases: ProviderLeases | None = None
    repository_name: str | None = None
    try:
        # Expose checkout .env GitHub credentials before the skills store reads config/skills/ (ADR 0253 decision 2).
        creds = resolve_factory_credentials(repo_root=resolve_factory_root(), mutate_environ=True)
        try:
            skills = load_skills_for_launch()
        except SkillsError as exc:
            raise DockerError(str(exc)) from None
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
        limits = docker_cloud_limits(req.docker_size)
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
        leases = _providers.acquire(
            store, consumer_kind=CONSUMER_KIND, label=f"Docker sandbox {response_id}",
            selections=sign_in_selections(req), ttl_seconds=DOCKER_LEASE_TTL_SECONDS,
        )
        for line in leases.lines():
            recorder.log(line)
        leases.bind(response_id)
        recorder.provider_leases(_providers.attachment_records(leases))
        access_env = _repository_access(repository_name, response_id, recorder)
        provider_env = _provider_environment(repository, recorder.log)
        admin_env = admin_launch_environment(req.admin)
        launch_api_env = mint_launch_credential(
            repository_name, {**os.environ, **creds.extra_env}, admin=req.admin, warn=recorder.log,
        )
        context = _workstation_context(
            req, display_name, repository_name,
            repository_access=bool(access_env), provider_access=_providers.attachments_for(leases),
            factory_host_access=factory_host_delivered(admin_env),
            resources=workstation_resources(limits, backend="docker"),
        )
        provider_plan = _providers.build_plan(
            env_base=_providers.launch_environment(provider_env, leases), workstation=context, leases=leases,
        )
        if skills.files:
            provider_plan.env["FACTORY_PROVIDER_STAGE"] = "1"
        _check(control)
        startup_env = _startup.startup_environment(
            context, req, repository_name, t3_url,
            access_env=access_env, provider_env=provider_plan.env,
            admin_env=admin_env, launch_api_env=launch_api_env,
        )
        if provider_plan.waits_for_staging or skills.files:
            # The startup script waits for /sandbox/.factory-providers-ready before it starts
            # T3, so staging must complete before the script begins.
            label = "Staging Provider credentials and Shared Agent Skills" if skills.files else "Staging Provider credentials"
            recorder.phase("providers", label)
            stage_attempted = True  # a failure from here on saves the Sign-ins back before the removal
            _providers.stage_signins(
                client, sandbox, provider_plan, log=recorder.log,
                extra_files=launch_files(skills) if skills.files else None,
            )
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
            sign_ins=_providers.attachment_records(leases),
            expires_at=_expires_at(running_resource or created_resource),
            cloudflare_enabled=False,
            is_vm=False,
        )
        if not defer_success:
            recorder.succeed(response)
        return DockerRunning(response=response, sandbox=created_resource)
    except DockerCancelled:
        # The cancel service owns the terminal state. If a sandbox appeared after its wait ended, remove it
        # here with its Sign-ins saved back, so a cancellation neither leaks a Docker resource nor a rotation.
        if created and sandbox:
            try:
                _providers.settle_sandbox(client, sandbox, _held(leases), attempted=stage_attempted, log=recorder.log)
            except Exception:  # noqa: BLE001 - the cancel service may have removed it already
                pass
        elif leases is not None:
            release_all(leases.all_leases())
        raise
    except Exception as exc:
        if control.cancelled.is_set():
            raise DockerCancelled from None
        recorder.fail(str(exc))
        if created and sandbox:
            try:
                _providers.settle_sandbox(client, sandbox, _held(leases), attempted=stage_attempted, log=recorder.log)
            except Exception:  # noqa: BLE001 - the launch failure is the one the caller needs
                pass
        elif leases is not None:
            release_all(leases.all_leases())
        if response_id:
            _revoke_access(response_id, recorder)
        raise
    finally:
        _control.unregister(launch_id)


def _held(leases: ProviderLeases | None) -> list[AccountLease]:
    return [] if leases is None else _providers.indexed(leases)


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
    warnings: list[str] = []
    leases = _providers.reattach(store, record, consumer_kind=CONSUMER_KIND, log=warnings.append)
    if not handle:
        release_all(lease for _, lease in leases)
        _revoke_access(sandbox_id or "docker-")
        raise DockerError("The Docker sandbox resource name is missing from its record.")
    try:
        providers = _providers.settle_sandbox(client, handle, leases, attempted=True, log=warnings.append)
    finally:
        _revoke_access(sandbox_id or f"docker-{handle}")
    result: dict[str, Any] = {
        "sandbox_id": sandbox_id or f"docker-{handle}",
        "terminated": True,
        "providers": providers,
    }
    if warnings:
        result["provider_warnings"] = warnings
    return result
