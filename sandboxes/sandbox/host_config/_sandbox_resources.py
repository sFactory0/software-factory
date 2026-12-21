"""Sandbox resource limits saved under Host Defaults, read when a launch of that sandbox type starts.

A saved limit applies to the next launch of its type, including a snapshot restore. A running sandbox keeps the
resources it started with. The Modal request minimums are fixed here; no setting changes them.
"""

from dataclasses import dataclass

from sandbox.workstation import ELASTIC_BURST, Resources

from ._registry import DOCKER_CLOUD_SIZES
from ._service import HostConfig

MODAL_CPU_REQUEST = 0.125
MODAL_MEMORY_REQUEST_MIB = 128


@dataclass(frozen=True)
class SandboxLimits:
    """One sandbox type's CPU and memory limits; ``None`` means no limit is set, so the backend's default applies.

    ``size`` names the Docker Cloud size the limits came from; the other sandbox types have no size.
    """

    cpu: int | None
    memory_mib: int | None
    size: str | None = None


def sandbox_limits(sandbox_type: str) -> SandboxLimits:
    """The resolved limits of one sandbox type: saved values, else the declared defaults."""
    config = HostConfig()
    values = {key.type: config.resolve(key.name) for key in config.registry.keys if key.sandbox_type == sandbox_type}
    if "sandbox-size" in values:
        cpus, memory_mib = _docker_size(values["sandbox-size"])
        return SandboxLimits(cpu=cpus, memory_mib=memory_mib, size=values["sandbox-size"])
    cpu, memory_gib = values.get("cpu-count"), values.get("memory-gib")
    return SandboxLimits(
        cpu=int(cpu) if cpu else None,
        memory_mib=int(memory_gib) * 1024 if memory_gib else None,
    )


def docker_cloud_limits(size: str | None) -> SandboxLimits:
    """One Docker Cloud launch's CPU and memory: the size the launch chose, else the saved Host Default."""
    if size is None:
        return sandbox_limits("docker-cloud")
    cpus, memory_mib = _docker_size(size)
    return SandboxLimits(cpu=cpus, memory_mib=memory_mib, size=size)


def modal_limits(vm: bool) -> SandboxLimits:
    """The saved CPU and memory hard limits of one Modal launch; a launch refuses when none is configured."""
    limits = sandbox_limits("modal-vm" if vm else "modal-gvisor")
    if limits.cpu is None or limits.memory_mib is None:
        raise ValueError("Modal sandbox limits are not configured; save a CPU and memory limit in Host Defaults.")
    return limits


def modal_resource_kwargs(limits: SandboxLimits) -> dict[str, tuple[float, float] | tuple[int, int]]:
    """The Modal ``cpu`` and ``memory`` arguments: the fixed request minimums with the launch's limits as hard limits.

    ``limits`` comes from :func:`modal_limits`, so both limits are set.
    """
    return {"cpu": (MODAL_CPU_REQUEST, float(limits.cpu)), "memory": (MODAL_MEMORY_REQUEST_MIB, limits.memory_mib)}


def workstation_resources(limits: SandboxLimits, *, backend: str) -> Resources:
    """The CPU and memory one launch's Workstation Context reports (ADR 0189, ADR 0210).

    Modal reports its request minimums, its hard limits and the elastic burst. Docker Cloud and OpenShell report
    what they configured; their burst is unknown, so no burst is claimed for them. An unset limit stays unknown.
    """
    if backend == "modal":
        return Resources(
            cpu_request=MODAL_CPU_REQUEST, cpu_limit=limits.cpu,
            memory_request_mib=MODAL_MEMORY_REQUEST_MIB, memory_limit_mib=limits.memory_mib, burst=ELASTIC_BURST,
        )
    if backend not in ("docker", "openshell"):
        raise ValueError(f"Workstation resources are not declared for the {backend!r} backend.")
    return Resources(size=limits.size, cpu_limit=limits.cpu, memory_limit_mib=limits.memory_mib)


def _docker_size(name: str | None) -> tuple[int, int]:
    for size, cpus, memory_mib in DOCKER_CLOUD_SIZES:
        if size == name:
            return cpus, memory_mib
    raise ValueError(f"Docker Cloud size {name!r} is not one of its supported sizes.")
