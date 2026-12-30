"""The Workstation Context: which kind of workstation an agent is running in.

One model describes where the agent runs, how it is isolated, which Trusted Device
or repository it belongs to, and what it can actually do. Detection prefers the
environment a launcher set; every other path is a documented fallback, so an
unknown fact stays explicit rather than being guessed.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
from typing import Any, Callable, Mapping, TypeVar

KINDS = (
    "modal-sandbox",
    "modal-vm-sandbox",
    "trusted-device",
    "openshell-sandbox",
    "docker-sandbox",
    "factory-host",
    "unknown",
)

KIND_LABELS = {
    "modal-sandbox": "Modal gVisor Sandbox",
    "modal-vm-sandbox": "Modal VM Sandbox",
    "trusted-device": "Trusted Device",
    "openshell-sandbox": "OpenShell Development Sandbox",
    "docker-sandbox": "Docker Cloud Development Sandbox",
    "factory-host": "Factory Host",
    "unknown": "Unknown workstation",
}

BACKENDS = ("modal", "native", "openshell", "docker", "host")
ISOLATIONS = ("gvisor", "vm", "none", "docker", "container")

DEVICE_CONFIG = Path(".config/software-factory/device.env")
DEFAULT_CONTEXT_PATH = Path("/etc/factory/workstation.json")
DEFAULT_MARKDOWN_PATH = Path("/etc/factory/workstation.md")
DEVICE_CONTEXT_PATH = Path(".config/software-factory/workstation.json")

UNKNOWN = "unknown"
# The burst sentence a Modal Workstation Context states. The request is the floor and the hard limit the ceiling;
# /proc/meminfo reports what the kernel exposes now, which can be less than the ceiling.
ELASTIC_BURST = (
    "CPU and memory burst elastically from the request up to the hard limit. "
    "/proc/meminfo may show less than the burst limit, so do not read it as the sandbox cap."
)
_NumberT = TypeVar("_NumberT", int, float)


def _or_unknown(value: object) -> object:
    return UNKNOWN if value is None else value


def _amount(value: object, unit: str) -> str:
    return UNKNOWN if value is None else f"{value} {unit}"


def _parse(raw: str | None, convert: Callable[[str], _NumberT]) -> _NumberT | None:
    """A number the environment carries; ``unknown``, blank, or unreadable text is an explicit unknown (None)."""
    if raw is None or raw.strip() in ("", UNKNOWN):
        return None
    try:
        return convert(raw.strip())
    except ValueError:
        return None


@dataclass(frozen=True)
class Resources:
    """The CPU and memory one launch configured. ``None`` is an explicit unknown, never a guessed value (ADR 0189)."""

    size: str | None = None
    cpu_request: float | None = None
    cpu_limit: int | None = None
    memory_request_mib: int | None = None
    memory_limit_mib: int | None = None
    burst: str | None = None

    def document(self) -> dict[str, object]:
        values: dict[str, object] = {
            "cpu": {"request": _or_unknown(self.cpu_request), "limit": _or_unknown(self.cpu_limit)},
            "memory": {
                "request_mib": _or_unknown(self.memory_request_mib),
                "limit_mib": _or_unknown(self.memory_limit_mib),
            },
            "burst": _or_unknown(self.burst),
        }
        return {"size": self.size, **values} if self.size else values

    def environment(self) -> dict[str, str]:
        values = {
            "WORKSTATION_CPU_REQUEST": str(_or_unknown(self.cpu_request)),
            "WORKSTATION_CPU_LIMIT": str(_or_unknown(self.cpu_limit)),
            "WORKSTATION_MEMORY_REQUEST_MIB": str(_or_unknown(self.memory_request_mib)),
            "WORKSTATION_MEMORY_LIMIT_MIB": str(_or_unknown(self.memory_limit_mib)),
            "WORKSTATION_BURST": str(_or_unknown(self.burst)),
        }
        if self.size:
            values["WORKSTATION_SIZE"] = self.size
        return values

    def markdown_lines(self) -> list[str]:
        lines = [
            f"- CPU: request {_amount(self.cpu_request, 'CPU')}, limit {_amount(self.cpu_limit, 'CPU')}",
            f"- Memory: request {_amount(self.memory_request_mib, 'MiB')}, limit {_amount(self.memory_limit_mib, 'MiB')}",
            f"- Burst: {_or_unknown(self.burst)}",
        ]
        return [f"- Size: `{self.size}`", *lines] if self.size else lines

    @classmethod
    def from_environment(cls, env: Mapping[str, str]) -> Resources:
        burst = (env.get("WORKSTATION_BURST") or "").strip()
        return cls(
            size=_clean(env.get("WORKSTATION_SIZE")),
            cpu_request=_parse(env.get("WORKSTATION_CPU_REQUEST"), float),
            cpu_limit=_parse(env.get("WORKSTATION_CPU_LIMIT"), int),
            memory_request_mib=_parse(env.get("WORKSTATION_MEMORY_REQUEST_MIB"), int),
            memory_limit_mib=_parse(env.get("WORKSTATION_MEMORY_LIMIT_MIB"), int),
            burst=None if burst in ("", UNKNOWN) else burst,
        )


@dataclass(frozen=True)
class WorkstationContext:
    """The identity of the workstation an agent session runs in."""

    kind: str
    backend: str | None = None
    isolation: str | None = None
    parent_device: str | None = None
    device_id: str | None = None
    sandbox_id: str | None = None
    hostname: str | None = None
    repository: str | None = None
    manifest_version: int | None = None
    manifest_digest: str | None = None
    playwright_image: str | None = None
    capabilities: tuple[str, ...] = field(default_factory=tuple)
    access: dict[str, str] = field(default_factory=dict)
    resources: Resources = field(default_factory=Resources)
    unknown: tuple[str, ...] = field(default_factory=tuple)

    @property
    def label(self) -> str:
        return KIND_LABELS.get(self.kind, KIND_LABELS["unknown"])

    def environment(self) -> dict[str, str]:
        """The environment a child process and an agent read as the same identity."""
        values = {
            "WORKSTATION_KIND": self.kind,
            "WORKSTATION_LABEL": self.label,
            "WORKSTATION_BACKEND": self.backend or "",
            "WORKSTATION_ISOLATION": self.isolation or "",
            "WORKSTATION_PARENT_DEVICE": self.parent_device or "",
            "WORKSTATION_DEVICE_ID": self.device_id or "",
            "WORKSTATION_SANDBOX_ID": self.sandbox_id or "",
            "WORKSTATION_HOSTNAME": self.hostname or "",
            "WORKSTATION_REPOSITORY": self.repository or "",
            "WORKSTATION_MANIFEST_VERSION": "" if self.manifest_version is None else str(self.manifest_version),
            "WORKSTATION_MANIFEST_DIGEST": self.manifest_digest or "",
            "WORKSTATION_PLAYWRIGHT_IMAGE": self.playwright_image or "",
            "WORKSTATION_CAPABILITIES": ",".join(self.capabilities),
            "WORKSTATION_UNKNOWN": ",".join(self.unknown),
        }
        values.update(self.resources.environment())
        for name, value in self.access.items():
            values[f"WORKSTATION_ACCESS_{name.upper()}"] = value
        return {name: value for name, value in values.items() if value}

    def document(self) -> dict[str, object]:
        return {
            "kind": self.kind,
            "label": self.label,
            "backend": self.backend,
            "isolation": self.isolation,
            "parent_device": self.parent_device,
            "device_id": self.device_id,
            "sandbox_id": self.sandbox_id,
            "hostname": self.hostname,
            "repository": self.repository,
            "manifest": {"version": self.manifest_version, "digest": self.manifest_digest},
            "playwright_image": self.playwright_image,
            "capabilities": list(self.capabilities),
            "access": dict(self.access),
            "resources": self.resources.document(),
            "unknown": list(self.unknown),
        }

    def _browser_testing_lines(self) -> list[str]:
        """How an agent tests in a browser here: the T3 Code browser first, the Playwright image when it cannot."""
        if "docker" in self.capabilities:
            docker = "- Docker here: available."
        else:
            docker = (
                "- Docker here: unavailable, so the Playwright image cannot run in this workstation; report that "
                "instead of substituting another browser."
            )
        return [
            "- Browser testing: use the T3 Code browser (`preview_*` tools) first; it is ready at launch.",
            "- Pull the Playwright image only when the T3 Code browser cannot meet a testing requirement, or when the "
            "tools Playwright provides would take too long to replace them.",
            f"- Playwright image: `{self.playwright_image}`",
            "- Run it as a temporary container where Docker is available, with the workspace mounted: "
            '`docker run --rm --ipc=host --network host -v "$PWD:/work" -w /work <image> <command>`. '
            "Write results into the workspace; the container is removed after the run.",
            docker,
        ]

    def markdown(self) -> str:
        """A stable instruction block for a provider's managed instruction file."""
        lines = [
            "## Workstation Context",
            "",
            f"You are on a **{self.label}**.",
            "",
            f"- Kind: `{self.kind}`",
            f"- Backend: `{self.backend or 'unknown'}`",
            f"- Isolation: `{self.isolation or 'unknown'}`",
        ]
        if self.parent_device:
            lines.append(f"- Parent device: `{self.parent_device}`")
        if self.sandbox_id:
            lines.append(f"- Sandbox: `{self.sandbox_id}`")
        if self.repository:
            lines.append(f"- Repository: `{self.repository}`")
        if self.manifest_version is not None:
            manifest = f"- Image Manifest: revision {self.manifest_version}"
            if self.manifest_digest:
                manifest += f" (`{self.manifest_digest}`)"
            lines.append(manifest)
        lines.extend(self.resources.markdown_lines())
        if self.capabilities:
            lines.append(f"- Capabilities: {', '.join(f'`{item}`' for item in self.capabilities)}")
        if self.access:
            readable = ", ".join(f"{name}={value}" for name, value in sorted(self.access.items()))
            lines.append(f"- Access: {readable}")
        if self.access.get("factory_host") == "available":
            lines += [
                "- Factory Dashboard testing: run `modal-sandbox agent-session start` for a one-time `login_url`; "
                "open that URL in the T3 Code shared browser instead of handling Basic Auth credentials.",
                "- The Agent Session renews for 30 minutes within the workflow deadline (at most 8 hours); run "
                "`modal-sandbox agent-session end <workflow_id>` when the workflow completes or is cancelled.",
            ]
        if self.unknown:
            lines.append(f"- Unknown here: {', '.join(self.unknown)}")
        if self.playwright_image:
            lines += self._browser_testing_lines()
        lines += [
            "",
            "Access lists what this workstation itself was given; nothing is inherited "
            "from its parent device.",
        ]
        return "\n".join(lines) + "\n"


def _clean(value: object) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _capabilities(raw: str | None) -> tuple[str, ...]:
    if not raw:
        return ()
    return tuple(sorted({part.strip() for part in raw.split(",") if part.strip()}))


def _read_device_identity(path: Path) -> dict[str, str]:
    """Read the installer's line-oriented device.env without importing a shell parser."""
    try:
        lines = path.expanduser().read_text(encoding="utf-8").splitlines()
    except OSError:
        return {}
    values: dict[str, str] = {}
    for line in lines:
        key, separator, value = line.partition("=")
        if separator and key.isidentifier():
            values[key.strip()] = value.strip()
    return values


def _from_environment(env: Mapping[str, str], home: Path) -> WorkstationContext | None:
    kind = _clean(env.get("WORKSTATION_KIND"))
    if kind not in KINDS:
        return None
    access = {
        name.removeprefix("WORKSTATION_ACCESS_").lower(): value
        for name, value in env.items()
        if name.startswith("WORKSTATION_ACCESS_") and _clean(value)
    }
    return WorkstationContext(
        kind=kind,
        backend=_clean(env.get("WORKSTATION_BACKEND")),
        isolation=_clean(env.get("WORKSTATION_ISOLATION")),
        parent_device=_clean(env.get("WORKSTATION_PARENT_DEVICE")),
        device_id=_clean(env.get("WORKSTATION_DEVICE_ID")),
        sandbox_id=_clean(env.get("WORKSTATION_SANDBOX_ID")),
        hostname=_clean(env.get("WORKSTATION_HOSTNAME")),
        repository=_clean(env.get("WORKSTATION_REPOSITORY")),
        manifest_version=_int(env.get("WORKSTATION_MANIFEST_VERSION")),
        manifest_digest=_clean(env.get("WORKSTATION_MANIFEST_DIGEST")),
        playwright_image=_clean(env.get("WORKSTATION_PLAYWRIGHT_IMAGE")),
        capabilities=_capabilities(env.get("WORKSTATION_CAPABILITIES")),
        access=access,
        resources=Resources.from_environment(env),
        unknown=tuple(part for part in (env.get("WORKSTATION_UNKNOWN") or "").split(",") if part),
    )


def _int(value: str | None) -> int | None:
    try:
        return int(value) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _from_document(document: Mapping[str, Any]) -> WorkstationContext | None:
    """Rebuild the context from its installed JSON document, refusing an unknown or malformed kind."""
    kind = _clean(document.get("kind"))
    if kind not in KINDS:
        return None
    manifest = document.get("manifest") if isinstance(document.get("manifest"), dict) else {}
    resources = document.get("resources") if isinstance(document.get("resources"), dict) else {}
    cpu = resources.get("cpu") if isinstance(resources.get("cpu"), dict) else {}
    memory = resources.get("memory") if isinstance(resources.get("memory"), dict) else {}

    def number(raw: object, convert: Callable[[str], _NumberT]) -> float | int | None:
        if isinstance(raw, bool):
            return None
        if isinstance(raw, (int, float)):
            return convert(raw)
        return _parse(raw if isinstance(raw, str) else None, convert)

    burst = resources.get("burst")
    access_raw = document.get("access") if isinstance(document.get("access"), dict) else {}
    capabilities = document.get("capabilities")
    unknown = document.get("unknown")
    return WorkstationContext(
        kind=kind,
        backend=_clean(document.get("backend")),
        isolation=_clean(document.get("isolation")),
        parent_device=_clean(document.get("parent_device")),
        device_id=_clean(document.get("device_id")),
        sandbox_id=_clean(document.get("sandbox_id")),
        hostname=_clean(document.get("hostname")),
        repository=_clean(document.get("repository")),
        manifest_version=_int(str(manifest["version"])) if manifest.get("version") is not None else None,
        manifest_digest=_clean(manifest.get("digest")),
        playwright_image=_clean(document.get("playwright_image")),
        capabilities=tuple(sorted({str(item) for item in capabilities if item})) if isinstance(capabilities, list) else (),
        access={str(key): str(value) for key, value in access_raw.items() if _clean(value)},
        resources=Resources(
            size=_clean(resources.get("size")),
            cpu_request=number(cpu.get("request"), float),
            cpu_limit=number(cpu.get("limit"), int),
            memory_request_mib=number(memory.get("request_mib"), int),
            memory_limit_mib=number(memory.get("limit_mib"), int),
            burst=_clean(burst) if burst != UNKNOWN else None,
        ),
        unknown=tuple(str(item) for item in unknown if item) if isinstance(unknown, list) else (),
    )


def _read_context_file(path: Path) -> WorkstationContext | None:
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return _from_document(document) if isinstance(document, dict) else None


def detect(env: Mapping[str, str] | None = None, *, home: Path | None = None) -> WorkstationContext:
    """Detect the current workstation, preferring an explicit launcher identity."""
    import os

    values = dict(os.environ if env is None else env)
    home_dir = Path(values.get("HOME") or Path.home()) if home is None else home
    explicit = _from_environment(values, home_dir)
    if explicit is not None:
        return explicit
    context_file = _clean(values.get("WORKSTATION_CONTEXT_FILE"))
    if env is None or context_file:
        installed = _read_context_file(Path(context_file or DEFAULT_CONTEXT_PATH))
        if installed is not None:
            return installed

    sandbox_name = _clean(values.get("SANDBOX_NAME")) or _clean(values.get("MODAL_SANDBOX_ID"))
    if _clean(values.get("OPENSHELL_SANDBOX_ID")) or values.get("OPENSHELL_SANDBOX_NAME"):
        device = _read_device_identity(home_dir / DEVICE_CONFIG)
        return WorkstationContext(
            kind="openshell-sandbox",
            backend="openshell",
            isolation="docker",
            parent_device=_clean(values.get("OPENSHELL_DEVICE_NAME")) or _clean(device.get("DEVICE_NAME")),
            device_id=_clean(device.get("DEVICE_ID")),
            sandbox_id=_clean(values.get("OPENSHELL_SANDBOX_NAME")) or _clean(values.get("OPENSHELL_SANDBOX_ID")),
            repository=_clean(values.get("GH_REPO")),
            manifest_version=1,
            capabilities=_capabilities(values.get("WORKSTATION_CAPABILITIES")),
        )

    if sandbox_name or _clean(values.get("MODAL_TASK_ID")) or _clean(values.get("MODAL_APP_NAME")):
        vm = _clean(values.get("WORKSTATION_ISOLATION")) == "vm" or values.get("ENABLE_DOCKER") == "1"
        capabilities = ["t3"] if values.get("ENABLE_T3") == "1" else []
        capabilities += ["docker"] if values.get("ENABLE_DOCKER") == "1" else []
        capabilities += ["browser"] if values.get("ENABLE_BROWSER") == "1" else []
        capabilities += ["cloudflare"] if values.get("ENABLE_CLOUDFLARE") != "0" else []
        capabilities += ["modal"] if values.get("ENABLE_MODAL") == "1" else []
        capabilities += ["xfce"] if values.get("ENABLE_XFCE") == "1" else []
        return WorkstationContext(
            kind="modal-vm-sandbox" if vm else "modal-sandbox",
            backend="modal",
            isolation="vm" if vm else "gvisor",
            sandbox_id=sandbox_name,
            repository=_clean(values.get("GH_REPO")),
            capabilities=tuple(sorted(set(capabilities))),
        )

    if values.get("FACTORY_BACKEND_LOCAL") == "1" or _clean(values.get("FACTORY_INSTANCE_ROLE")):
        return WorkstationContext(
            kind="factory-host",
            backend="host",
            isolation="none",
            hostname=_clean(values.get("HOSTNAME")),
            capabilities=("docker", "factory-host", "t3"),
            access={"factory_host": "admin"},
        )

    device = _read_device_identity(home_dir / DEVICE_CONFIG)
    if device.get("DEVICE_ID"):
        return WorkstationContext(
            kind="trusted-device",
            backend="native",
            isolation="none",
            device_id=_clean(device.get("DEVICE_ID")),
            hostname=_clean(values.get("HOSTNAME")),
            access={"factory_host": "device", "github": "device"},
            capabilities=tuple(
                item for item in ("docker", "openshell") if device.get(f"OPENSHELL_{item.upper()}") == "1"
            ),
        )

    installed = _read_context_file(Path(context_file or DEFAULT_CONTEXT_PATH))
    if installed is not None:
        return installed
    return WorkstationContext(kind="unknown", unknown=("workstation kind",))
