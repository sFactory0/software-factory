"""Launch and terminate OpenShell Development Sandboxes on a Trusted Device (ADR 0205)."""

from __future__ import annotations

import base64
import json
import re
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

from sandbox.config import TIMEOUT_SECS
from sandbox.core import LaunchRequest, LaunchResponse
from sandbox.github_app import GitHubAppError, issue_for_launch, revoke_launch
from sandbox.skills import SkillsError, launch_files, load_skills_for_launch
from sandbox.host_config import factory_host_delivered, sandbox_limits, workstation_resources
from sandbox.sign_in_consumers import AccountLease, release_all, settle_removed
from sandbox.sign_ins import ProviderLeases
from sandbox.trusted_devices import _state, _transport
from sandbox.trusted_devices._models import DeviceRecord, public_device

from . import _control, _output, _providers, _scripts
from ._errors import OpenShellCancelled, OpenShellError
from ._image import local_image_tag, policy_text, published_repository, published_tag
from ._launch_request import (
    default_name as _default_name,
    factory_access_host as _access_host,
    factory_host_environment as _factory_host_environment,
    factory_host_ssh_policy as _factory_host_ssh_policy,
    layers as _layers,
    owner as _owner,
    provider_environment as _provider_environment,
    repository as _repository,
    sandbox_name as _sandbox_name,
    sign_in_selections as _sign_in_selections,
    workstation_context,
)
from ._launch_store import LaunchRecorder, redact
from ._registry import RegistryError, published_digest

T3_PORT = _scripts.T3_PORT
CONSUMER_KIND = "openshell_sandbox"
# A sandbox runs up to 24 hours and five minutes, so every lease outlives it and a late save-back stays fenced.
LEASE_TTL_SECONDS = TIMEOUT_SECS + 300
_ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")


@dataclass
class OpenShellRunning:
    """The launch result shape the rest of the app reads (`response`)."""

    response: LaunchResponse
    device: DeviceRecord

    @property
    def sandbox(self) -> OpenShellRunning:
        return self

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


def _device(store, reference: str, *, require_ready: bool = True) -> DeviceRecord:
    state = _state.read(store)
    wanted = (reference or "").strip().casefold()
    row = next(
        (item for item in state.devices if item.id == reference or item.name.casefold() == wanted),
        None,
    )
    if row is None:
        raise OpenShellError("The selected Trusted Device is not registered in Factory Settings.")
    if row.access_state != "installed":
        raise OpenShellError("Install Factory access on the selected Trusted Device before launching OpenShell.")
    if not require_ready:
        return row
    readiness = public_device(row)["workstation"]["openshell"]
    if not readiness["ready"]:
        raise OpenShellError(readiness["reason"] or "OpenShell is not ready on the selected Trusted Device.")
    return row


def _published_digest(repository: str, tag: str) -> str:
    """The digest of the published environment image. A launch refuses rather than building it (ADR 0201)."""
    try:
        digest = published_digest(repository, tag)
    except RegistryError as exc:
        raise OpenShellError(f"The OpenShell environment image could not be checked on Docker Hub. {exc} Retry shortly.") from None
    if digest is None:
        raise OpenShellError(
            "The Development Sandbox environment image for this Factory revision is not published on Docker Hub. "
            "Run the Development Sandbox Environment Image workflow for this revision, make its repository public, "
            f"then retry. A launch never builds it ({repository}:{tag})."
        )
    return digest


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
) -> OpenShellRunning:
    """Run one tracked OpenShell launch over Tailscale SSH, with live logs and a cancel path."""
    if req.from_snapshot:
        raise OpenShellError("OpenShell does not support filesystem snapshots in the initial scope.")
    try:
        skills = load_skills_for_launch()
    except SkillsError as exc:
        raise OpenShellError(str(exc)) from None
    launch_id = launch_id or uuid4().hex
    control = control or _control.register(launch_id)
    recorder = recorder or _Recorder(log_cb)
    if control.cancelled.is_set():
        raise OpenShellCancelled
    sandbox_name: str | None = None
    response_id: str | None = None
    device: DeviceRecord | None = None
    created = False
    stage_attempted = False
    provider_plan: _providers.ProviderPlan | None = None
    leases: ProviderLeases | None = None
    try:
        device = _device(store, req.backend_device or "")
        if client is None:
            from sandbox.trusted_devices import _ssh

            if not _ssh.available(device):
                raise OpenShellError(
                    "The Trusted Device's Tailscale address is unknown. Connect it through the Tailscale scan, then retry."
                )
        repository = _repository(req)
        base = (req.name or _default_name(repository) or "sandbox").strip()
        base = re.sub(r"[^A-Za-z0-9_-]+", "-", base).strip("-") or "sandbox"
        sandbox_name = _sandbox_name(base)
        response_id = f"openshell-{device.id}-{sandbox_name}"
        layers = _layers(req)
        image_repository = published_repository(_owner())
        recorder.phase("image", "Checking the published development sandbox environment image")
        digest = _published_digest(image_repository, published_tag(layers=layers))
        repository_name = repository.full_name if repository is not None else None
        # Persist the launch id before any capability exists, so cancellation can revoke it
        # even when the device never reported a sandbox name.
        record_sandbox_id = getattr(recorder, "sandbox_id", None)
        if callable(record_sandbox_id):
            record_sandbox_id(response_id)
        access_env = _repository_access(repository_name, response_id, recorder)
        provider_env = _provider_environment(repository, recorder.log)
        factory_env = _factory_host_environment(repository)
        leases = _providers.acquire(
            store, consumer_kind=CONSUMER_KIND, label=f"OpenShell sandbox {response_id}",
            selections=_sign_in_selections(req), ttl_seconds=LEASE_TTL_SECONDS,
        )
        for line in leases.lines():
            recorder.log(line)
        # Bound before the sandbox exists, so a cancelled launch can still find and release these leases.
        leases.bind(response_id)
        recorder.provider_leases(_providers.attachment_records(leases))
        limits = sandbox_limits("openshell")  # one resolved result feeds the create flags and the context
        context = workstation_context(
            req, device, sandbox_name, repository_name,
            repository_access=bool(access_env), provider_access=_providers.attachments_for(leases),
            factory_host_access=factory_host_delivered(factory_env), resources=workstation_resources(limits, backend="openshell"),
        )
        provider_plan = _providers.build_plan(
            env_base=_providers.launch_environment(provider_env, leases), workstation=context, leases=leases,
        )
        if skills.files:
            provider_plan.env["FACTORY_PROVIDER_STAGE"] = "1"
        env_args, labels = _create_arguments(
            context, req, repository_name, sandbox_name, device.id,
            access_env=access_env, provider_env=provider_plan.env, factory_env=factory_env,
        )
        recorder.sandbox(sandbox_name, None, sandbox_id=response_id)
        policy_kwargs = {"factory_host": _access_host(access_env), **_factory_host_ssh_policy(factory_env)}
        command = _scripts.prepare(
            image_ref=f"{image_repository}@{digest}",
            local_image=local_image_tag(digest),
            policy_b64=base64.b64encode(
                policy_text(**policy_kwargs).encode("utf-8")
            ).decode("ascii"),
            name=sandbox_name,
            env_args=env_args,
            labels=labels,
            resource_flags=_scripts.limit_flags(limits),
        )
        output = _run_stream(device, command, recorder, control, client=client, timeout=1500)
        created = True
        created_json = _output.json_between(output, _scripts.CREATE_BEGIN, _scripts.CREATE_END, "OpenShell did not return sandbox metadata.")
        sandbox_name = str(created_json.get("name") or created_json.get("sandbox") or sandbox_name)
        service_url, device_port = _output.service_url(created_json), None
        forwarded = _output.forward(output)
        if forwarded:
            device_port, service_url = forwarded
        if not service_url:
            raise OpenShellError(
                "The OpenShell sandbox started, but its T3 service URL was not reported. "
                "Check `openshell service list` on the Trusted Device."
            )
        if device_port is None and _output.is_loopback(service_url):
            detail = _startup_logs(device, sandbox_name, client=client, recorder=recorder)
            cleanup(device, sandbox_name, None, client=client)
            created = False  # removed before any credential was staged, so the leases are released, not saved
            if detail:
                tail = "\n".join(detail.splitlines()[-40:]).strip()
                raise OpenShellError(
                    "The sandbox started, but T3 Code did not become ready on the Trusted Device. "
                    f"Startup log:\n{tail}"
                )
            raise OpenShellError(
                "The Trusted Device's OpenShell gateway returned a device-local T3 URL. "
                "Enable Tailscale on the device or configure the OpenShell gateway service domain, then retry."
            )
        if provider_plan.waits_for_staging or skills.files:
            label = "Staging Provider credentials and Shared Agent Skills" if skills.files else "Staging Provider credentials"
            recorder.phase("providers", label)
            stage_attempted = True  # a failure from here on saves the Sign-ins back before the removal
            _providers.stage_signins(
                device, sandbox_name, provider_plan, client=client,
                extra_files=launch_files(skills) if skills.files else None,
            )
            recorder.log("factory: Provider credentials are ready")
        recorder.sandbox(sandbox_name, device_port)
        pair = _scripts.pair(
            name=sandbox_name,
            base_url=service_url.rstrip("/"),
            label=f"OpenShell on {device.name}",
        )
        pair_output = _run_stream(device, pair, recorder, control, client=client, timeout=600)
        pairing = _output.json_between(pair_output, _scripts.PAIR_BEGIN, _scripts.PAIR_END, "OpenShell did not return a T3 Pairing URL.")
        if control.cancelled.is_set():
            raise OpenShellCancelled
        t3_url = service_url.rstrip("/")
        response = LaunchResponse(
            sandbox_id=response_id,
            app_name=req.name or base,
            sandbox_name=sandbox_name,
            backend="openshell",
            device_id=device.id,
            device_name=device.name,
            t3_url=t3_url,
            t3_port=T3_PORT,
            t3_pair_url=_output.pairing_url(pairing, t3_url),
            device_port=device_port,
            providers=provider_plan.access() if provider_plan is not None else {},
            sign_ins=_providers.attachment_records(leases) if leases is not None else [],
            cloudflare_enabled=False,
            is_vm=False,
        )
        if not defer_success:
            recorder.succeed(response)
        return OpenShellRunning(response=response, device=device)
    except OpenShellCancelled:
        # The cancel service owns the terminal state and the removal once a sandbox exists, so a killed
        # worker never reports failure over a pending-cleanup record. Before a sandbox exists, nothing ran.
        if leases is not None and not created:
            release_all(leases.all_leases())
        raise
    except Exception as exc:
        if control.cancelled.is_set():
            raise OpenShellCancelled from None
        recorder.fail(str(exc))
        if created and sandbox_name and device is not None:
            try:
                _settle_sandbox(device, sandbox_name, None, _held(leases), client=client,
                                attempted=stage_attempted, log=recorder.log)
            except Exception:  # noqa: BLE001 - the launch failure is the one the caller needs
                pass
        elif leases is not None:
            release_all(leases.all_leases())
        if response_id:
            _revoke_access(response_id, recorder)
        raise
    finally:
        _control.unregister(launch_id)


def _label_value(value: str, *, fallback: str = "unknown") -> str:
    """A label value OpenShell accepts: no path separators or other punctuation."""
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "-", (value or "").strip()).strip("-._")
    return cleaned[:63] or fallback

def _repository_access(
    repository: str | None, sandbox_id: str, recorder: LaunchRecorder | _Recorder
) -> dict[str, str]:
    """Issue this launch's one-repository capability, or fail closed when it cannot be issued."""
    try:
        env = issue_for_launch(repository, sandbox_id, backend="openshell")
    except GitHubAppError as exc:
        raise OpenShellError(str(exc)) from None
    if env:
        recorder.log("factory: GitHub access is scoped to this launch and repository")
    return env

def _revoke_access(sandbox_id: str, recorder: LaunchRecorder | _Recorder | None = None) -> None:
    """Disable the launch capability and its tokens; a GitHub failure stays visible."""
    try:
        result = revoke_launch(sandbox_id)
    except Exception as exc:  # noqa: BLE001 - cleanup must never hide the launch error
        result = {"pending": 1, "error": str(exc)}
    if result.get("error") and recorder is not None:
        recorder.log(f"factory: {result['error']}")

def _create_arguments(
    context: WorkstationContext,
    req: LaunchRequest,
    repository: str | None,
    sandbox_name: str,
    device_id: str,
    *,
    access_env: dict[str, str] | None = None,
    provider_env: dict[str, str] | None = None,
    factory_env: dict[str, str] | None = None,
) -> tuple[str, str]:
    import shlex

    env = context.environment()
    env.update({
        # OpenShell's policy runs the image as uid 1000; the image itself is root-based
        # because Modal always runs containers as root (ADR 0201).
        "HOME": "/sandbox",
        "T3_PORT": str(T3_PORT),
        "WORKSTATION_HOSTNAME": context.hostname or "",
        "WORKSTATION_CONTEXT_FILE": "/sandbox/.config/software-factory/workstation.json",
        "WORKSTATION_CONTEXT_MARKDOWN": "/sandbox/.config/software-factory/workstation.md",
        "WORKSTATION_CONTEXT_B64": base64.b64encode(
            json.dumps(context.document(), separators=(",", ":")).encode("utf-8")
        ).decode("ascii"),
        "WORKSTATION_CONTEXT_MARKDOWN_B64": base64.b64encode(context.markdown().encode("utf-8")).decode("ascii"),
    })
    if access_env:
        env.update(access_env)
    if provider_env:
        env.update(provider_env)
    if factory_env:
        env.update(factory_env)
    if repository:
        env["GH_REPO"] = repository
        env["GITHUB_BRANCH"] = req.github_branch or "main"
        if req.full_clone:
            env["FULL_CLONE"] = "1"
    env_args = " ".join(
        f"--env {shlex.quote(f'{key}={value}')}" for key, value in sorted(env.items()) if value
    )
    labels = f"--label factory=software-factory --label device={_label_value(device_id)}"
    if repository:
        labels += f" --label repository={_label_value(repository)}"
    return env_args, labels


def _run_stream(
    device: DeviceRecord,
    command: str,
    recorder: LaunchRecorder | _Recorder,
    control: _control.LaunchControl,
    *,
    client=None,
    timeout: int,
) -> str:
    from sandbox.host_config._errors import Rejected, Unavailable
    from sandbox.trusted_devices._models import TrustedDeviceError

    if control.cancelled.is_set():
        raise OpenShellCancelled
    try:
        stream = _transport.stream(device, command, client=client, timeout=timeout)
        control.attach(stream)
        lines: list[str] = []
        try:
            for line in stream:
                if control.cancelled.is_set():
                    break
                clean = _ANSI.sub("", line)
                lines.append(clean)
                recorder.log(clean)
            code = stream.wait()
        finally:
            control.detach(stream)
            try:
                stream.close()
            except Exception:  # noqa: BLE001, S110
                pass
    except (TrustedDeviceError, Rejected, Unavailable) as exc:
        raise OpenShellError(str(exc)) from None
    if control.cancelled.is_set():
        raise OpenShellCancelled
    if code:
        tail = "\n".join(lines[-40:]).strip()
        raise OpenShellError(tail[-1500:] or f"The Trusted Device command exited {code}.")
    return "\n".join(lines)


def cleanup(device: DeviceRecord, name: str, port: int | None, *, client=None) -> str:
    """Delete one sandbox and its forward; safe to repeat after a partial launch."""
    result = _transport.run(device, _scripts.cleanup(name=name, port=port), client=client, timeout=180)
    return str(result.get("output") or "")


def _startup_logs(device: DeviceRecord, name: str, *, client=None, recorder=None) -> str:
    """Read the sandbox's startup and T3 logs, and add them to the launch transcript."""
    try:
        result = _transport.run(device, _scripts.logs(name=name), client=client, timeout=90)
    except Exception:  # noqa: BLE001 - a missing log must not hide the launch error
        return ""
    lines = [
        _ANSI.sub("", line)
        for line in str(result.get("output") or "").splitlines()
        if not line.startswith(_scripts.LOGS)
    ]
    text = redact("\n".join(lines).strip())
    if recorder is not None and text:
        for line in text.splitlines():
            recorder.log(line)
    return text


def terminate(record, *, store, client=None) -> dict[str, Any]:
    """Delete one OpenShell sandbox on the device named by its Sandbox Features record."""
    device_ref = getattr(record, "device_id", None) or ""
    device = _device(store, device_ref, require_ready=False)
    name = getattr(record, "sandbox_name", None) or ""
    if not name:
        _revoke_access(getattr(record, "sandbox_id", None) or f"openshell-{device.id}-")
        raise OpenShellError("The OpenShell sandbox name is missing from its record.")
    warnings: list[str] = []
    leases = _providers.reattach(store, record, consumer_kind=CONSUMER_KIND, log=warnings.append)
    try:
        providers = _settle_sandbox(device, name, getattr(record, "device_port", None), leases,
                                    client=client, attempted=True, log=warnings.append)
    finally:
        _revoke_access(getattr(record, "sandbox_id", None) or f"openshell-{device.id}-{name}")
    result: dict[str, Any] = {
        "sandbox_id": record.sandbox_id,
        "terminated": True,
        "providers": providers,
    }
    if warnings:
        result["provider_warnings"] = warnings
    return result


def _held(leases: ProviderLeases | None) -> list[AccountLease]:
    return [] if leases is None else _providers.indexed(leases)


def _confirmed_removal(device: DeviceRecord, name: str, port: int | None, *, client=None) -> None:
    """Delete the sandbox, and fail unless the device confirms it is gone."""
    output = cleanup(device, name, port, client=client)
    if "error" in output.casefold() and name in output:
        raise OpenShellError(output.strip()[-400:] or "OpenShell did not confirm deletion.")


def _settle_sandbox(
    device: DeviceRecord,
    name: str,
    port: int | None,
    leases: list[AccountLease],
    *,
    client=None,
    attempted: bool,
    log=None,
) -> dict[str, list[str]]:
    """Save the Sign-ins back over the device, remove the sandbox, then release or hold every lease."""
    return settle_removed(
        leases,
        read_blob=_providers.blob_reader(device, name, client=client),
        remove=lambda: _confirmed_removal(device, name, port, client=client),
        attempted=attempted,
        log=log,
    )


