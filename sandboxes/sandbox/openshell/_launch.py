"""Launch and terminate OpenShell Development Sandboxes on a Trusted Device (ADR 0197)."""

from __future__ import annotations

import base64
import json
import re
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

from shared.image import manifest_digest

from sandbox.core import LaunchRequest, LaunchResponse
from sandbox.trusted_devices import _state, _transport
from sandbox.trusted_devices._models import DeviceRecord, public_device
from sandbox.workstation import WorkstationContext

from . import _control, _scripts
from ._image import (
    DEFAULT_LAYERS,
    local_image_tag,
    policy_text,
    published_repository,
    published_tag,
)
from ._launch_store import LaunchRecorder, redact
from ._registry import RegistryError, published_digest

T3_PORT = _scripts.T3_PORT
# OpenShell rejects a sandbox name longer than 19 characters or outside the
# DNS-1123 label shape ("name exceeds maximum length (25 > 19)").
_SANDBOX_NAME_LIMIT = 19
_SANDBOX_NAME_SUFFIX = 6
_ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")


class OpenShellError(ValueError):
    """A refused or failed OpenShell launch, with a message safe to show the operator."""


class OpenShellCancelled(RuntimeError):
    """The operator cancelled this tracked launch; cleanup is handled by the cancel service."""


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

    def sandbox(self, name: str, port: int | None = None) -> None:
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


def workstation_context(req: LaunchRequest, device: DeviceRecord, name: str, repository: str | None) -> WorkstationContext:
    capabilities = ["browser", "docker-isolation", "openshell", "t3"]
    if req.modal:
        capabilities.append("modal")
    if req.react_native:
        capabilities.append("react-native")
    return WorkstationContext(
        kind="openshell-sandbox",
        backend="openshell",
        isolation="docker",
        parent_device=device.name,
        device_id=device.id,
        sandbox_id=name,
        hostname=device.device.get("hostname"),
        repository=repository,
        manifest_version=1,
        manifest_digest=manifest_digest(),
        capabilities=tuple(sorted(set(capabilities))),
        access={"github": "none", "factory_host": "none"},
    )


def _layers(req: LaunchRequest) -> tuple[str, ...]:
    layers = list(DEFAULT_LAYERS)
    if req.modal:
        layers.append("modal_tooling")
    if req.react_native:
        layers.append("react_native")
    return tuple(dict.fromkeys(layers))


def _sandbox_name(base: str) -> str:
    """A DNS-1123 label no longer than OpenShell's sandbox-name limit."""
    stem = re.sub(r"[^a-z0-9]+", "-", (base or "").strip().lower()).strip("-") or "sandbox"
    room = _SANDBOX_NAME_LIMIT - _SANDBOX_NAME_SUFFIX - 1
    stem = stem[:room].rstrip("-") or "sandbox"
    return f"{stem}-{uuid4().hex[:_SANDBOX_NAME_SUFFIX]}"


def _owner() -> str:
    from sandbox.deployments._ghcr import resolve_ghcr_coordinates

    return resolve_ghcr_coordinates()[0]


def _published_digest(repository: str, tag: str) -> str:
    """The digest of the published environment image. A launch refuses rather than building it (ADR 0192)."""
    try:
        digest = published_digest(repository, tag)
    except RegistryError as exc:
        raise OpenShellError(f"The OpenShell environment image could not be checked on GHCR. {exc} Retry shortly.") from None
    if digest is None:
        raise OpenShellError(
            "The OpenShell environment image for this Factory revision is not published on GHCR. "
            "Run the OpenShell Environment Image workflow for this revision, make its package public, then retry. "
            f"A launch never builds it ({repository}:{tag})."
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
    launch_id = launch_id or uuid4().hex
    control = control or _control.register(launch_id)
    recorder = recorder or _Recorder(log_cb)
    if control.cancelled.is_set():
        raise OpenShellCancelled
    sandbox_name: str | None = None
    device: DeviceRecord | None = None
    created = False
    try:
        device = _device(store, req.backend_device or "")
        if client is None:
            from sandbox.trusted_devices import _ssh

            if not _ssh.available(device):
                raise OpenShellError(
                    "The Trusted Device's Tailscale address is unknown. Connect it through the Tailscale scan, then retry."
                )
        layers = _layers(req)
        image_repository = published_repository(_owner())
        recorder.phase("image", "Checking the published OpenShell environment image")
        digest = _published_digest(image_repository, published_tag(layers=layers))
        repository = (req.repo or "").strip().rstrip("/") or None
        base = (req.name or (repository.rsplit("/", 1)[-1] if repository else "") or "sandbox").strip()
        base = re.sub(r"[^A-Za-z0-9_-]+", "-", base).strip("-") or "sandbox"
        sandbox_name = _sandbox_name(base)
        context = workstation_context(req, device, sandbox_name, repository)
        env_args, labels = _create_arguments(context, req, repository, sandbox_name, device.id)
        recorder.sandbox(sandbox_name, None)
        command = _scripts.prepare(
            image_ref=f"{image_repository}@{digest}",
            local_image=local_image_tag(digest),
            policy_b64=base64.b64encode(policy_text().encode("utf-8")).decode("ascii"),
            name=sandbox_name,
            env_args=env_args,
            labels=labels,
        )
        output = _run_stream(device, command, recorder, control, client=client, timeout=1500)
        created = True
        created_json = _json_between(output, _scripts.CREATE_BEGIN, _scripts.CREATE_END, "OpenShell did not return sandbox metadata.")
        sandbox_name = str(created_json.get("name") or created_json.get("sandbox") or sandbox_name)
        service_url, device_port = _service_url(created_json), None
        forwarded = _forward(output)
        if forwarded:
            device_port, service_url = forwarded
        if not service_url:
            raise OpenShellError(
                "The OpenShell sandbox started, but its T3 service URL was not reported. "
                "Check `openshell service list` on the Trusted Device."
            )
        if device_port is None and _is_loopback(service_url):
            cleanup(device, sandbox_name, None, client=client)
            raise OpenShellError(
                "The Trusted Device's OpenShell gateway returned a device-local T3 URL. "
                "Enable Tailscale on the device or configure the OpenShell gateway service domain, then retry."
            )
        recorder.sandbox(sandbox_name, device_port)
        pair = _scripts.pair(
            name=sandbox_name,
            base_url=service_url.rstrip("/"),
            label=f"OpenShell on {device.name}",
        )
        pair_output = _run_stream(device, pair, recorder, control, client=client, timeout=600)
        pairing = _json_between(pair_output, _scripts.PAIR_BEGIN, _scripts.PAIR_END, "OpenShell did not return a T3 Pairing URL.")
        if control.cancelled.is_set():
            raise OpenShellCancelled
        t3_url = service_url.rstrip("/")
        response = LaunchResponse(
            sandbox_id=f"openshell-{device.id}-{sandbox_name}",
            app_name=req.name or base,
            sandbox_name=sandbox_name,
            backend="openshell",
            device_id=device.id,
            device_name=device.name,
            t3_url=t3_url,
            t3_port=T3_PORT,
            t3_pair_url=_pairing_url(pairing, t3_url),
            device_port=device_port,
            cloudflare_enabled=False,
            is_vm=False,
        )
        if not defer_success:
            recorder.succeed(response)
        return OpenShellRunning(response=response, device=device)
    except OpenShellCancelled:
        # The cancel service owns the terminal state and cleanup, so a killed worker
        # never reports failure or overwrites a pending-cleanup record.
        raise
    except Exception as exc:
        if control.cancelled.is_set():
            raise OpenShellCancelled from None
        recorder.fail(str(exc))
        if created and sandbox_name and device is not None:
            try:
                cleanup(device, sandbox_name, None, client=client)
            except Exception:  # noqa: BLE001, S110
                pass
        raise
    finally:
        _control.unregister(launch_id)


def _label_value(value: str, *, fallback: str = "unknown") -> str:
    """A label value OpenShell accepts: no path separators or other punctuation."""
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "-", (value or "").strip()).strip("-._")
    return cleaned[:63] or fallback


def _create_arguments(
    context: WorkstationContext,
    req: LaunchRequest,
    repository: str | None,
    sandbox_name: str,
    device_id: str,
) -> tuple[str, str]:
    import shlex

    env = context.environment()
    env.update({
        "T3_PORT": str(T3_PORT),
        "WORKSTATION_HOSTNAME": context.hostname or "",
        "WORKSTATION_CONTEXT_FILE": "/sandbox/.config/software-factory/workstation.json",
        "WORKSTATION_CONTEXT_MARKDOWN": "/sandbox/.config/software-factory/workstation.md",
        "WORKSTATION_CONTEXT_B64": base64.b64encode(
            json.dumps(context.document(), separators=(",", ":")).encode("utf-8")
        ).decode("ascii"),
        "WORKSTATION_CONTEXT_MARKDOWN_B64": base64.b64encode(context.markdown().encode("utf-8")).decode("ascii"),
    })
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


def terminate(record, *, store, client=None) -> dict[str, Any]:
    """Delete one OpenShell sandbox on the device named by its Sandbox Features record."""
    device_ref = getattr(record, "device_id", None) or ""
    device = _device(store, device_ref, require_ready=False)
    name = getattr(record, "sandbox_name", None) or ""
    if not name:
        raise OpenShellError("The OpenShell sandbox name is missing from its record.")
    port = getattr(record, "device_port", None)
    output = cleanup(device, name, port, client=client)
    if "error" in output.casefold() and name in output:
        raise OpenShellError(output.strip()[-400:] or "OpenShell did not confirm deletion.")
    return {"sandbox_id": record.sandbox_id, "terminated": True}


def _service_url(created: dict) -> str | None:
    urls = created.get("service_urls")
    if isinstance(urls, dict):
        for value in urls.values():
            if isinstance(value, str) and value.startswith("http"):
                return value
    for key in ("service_url", "url"):
        value = created.get(key)
        if isinstance(value, str) and value.startswith("http"):
            return value
    return None


def _forward(output: str) -> tuple[int, str] | None:
    """Read the device-bound Tailscale forward a local OpenShell service needed."""
    for line in reversed(output.splitlines()):
        if not line.startswith(_scripts.FORWARD):
            continue
        parts = line[len(_scripts.FORWARD):].split()
        if len(parts) == 2 and parts[0].isdigit() and parts[1].startswith("http"):
            return int(parts[0]), parts[1]
    return None


def _is_loopback(url: str) -> bool:
    from urllib.parse import urlsplit

    host = (urlsplit(url).hostname or "").casefold()
    return host in {"localhost", "127.0.0.1", "::1", "openshell.localhost"} or host.endswith(".localhost")


def _json_between(output: str, begin: str, end: str, error: str) -> dict:
    start = output.rfind(begin)
    finish = output.rfind(end)
    if start < 0 or finish <= start:
        raise OpenShellError(error + " " + (output.strip()[-400:] or ""))
    body = output[start + len(begin):finish].strip()
    try:
        value = json.loads(body)
    except ValueError:
        decoder = json.JSONDecoder()
        value = None
        for index, character in enumerate(body):
            if character not in "[{":
                continue
            try:
                candidate, _ = decoder.raw_decode(body[index:])
            except ValueError:
                continue
            if isinstance(candidate, dict):
                value = candidate
                break
        if value is None:
            raise OpenShellError(error) from None
    if not isinstance(value, dict):
        raise OpenShellError(error)
    return value


def _pairing_url(payload: dict, t3_url: str) -> str:
    url = payload.get("url")
    if isinstance(url, str) and url.startswith("http"):
        return url
    credential = payload.get("credential")
    if isinstance(credential, str) and credential:
        return f"{t3_url.rstrip('/')}/pair#token={credential}"
    raise OpenShellError("OpenShell created the sandbox, but T3 did not return a Pairing URL.")
