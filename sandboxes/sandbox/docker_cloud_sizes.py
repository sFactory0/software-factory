"""Docker Cloud's supported CPU and memory pairs, declared once (ADR 0210, VISION principle 12).

Each row is (size name, CPUs, memory in MiB), in the order Docker Cloud's compute sizes table lists them. The Host
Defaults key, the Fresh Launch dialog and the launch path all read this module, so a size is one entry here.
This module imports nothing, so the launch-option table and the host configuration can both load it.
"""

DOCKER_CLOUD_SIZES: tuple[tuple[str, int, int], ...] = (
    ("micro", 1, 2048), ("small", 2, 4096), ("medium", 4, 8192), ("large", 8, 16384), ("xl", 16, 32768),
)
DEFAULT_DOCKER_CLOUD_SIZE = "medium"
DOCKER_CLOUD_SIZE_CHOICES: tuple[tuple[str, str], ...] = tuple(
    (name, f"{cpus} CPU, {memory_mib // 1024} GiB ({name})") for name, cpus, memory_mib in DOCKER_CLOUD_SIZES
)
