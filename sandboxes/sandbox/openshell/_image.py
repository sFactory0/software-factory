"""The shared Development Sandbox environment image and its OpenShell policy (ADR 0201, ADR 0221).

The image is built from the same Image Manifest for all backends and published
to Docker Hub; this module keeps the OpenShell-facing names and the runtime
filesystem/network policy.
"""

from __future__ import annotations

from urllib.parse import urlsplit

from shared.image._dockerfile import (
    DEFAULT_LAYERS,
    PUBLISHED_REPOSITORY,
    SANDBOX_HOME,
    SANDBOX_UID,
    build_context,
    dockerfile,
    environment_fingerprint,
    local_image_tag,
    published_repository,
    published_tag,
    resolve_owner,
)
from shared.image._paths import SHARED_DIR

POLICY_NAME = "openshell-policy.yaml"
_POLICY_TAIL = """

  factory_host:
    endpoints:
      - {host: %(host)s, port: 443, protocol: rest, enforcement: enforce, access: read-write}
    binaries:
      - {path: /usr/local/bin/git-credential-factory}
      - {path: /usr/local/bin/gh}
      - {path: /usr/bin/python3}
      - {path: /usr/bin/python3.12}
"""

_POLICY_SSH_TAIL = """
  factory_host_ssh:
    endpoints:
      - {host: %(host)s, port: %(port)d, protocol: tcp}
    binaries:
      - {path: /usr/bin/ssh}
      - {path: /usr/bin/scp}
"""


def policy_text(
    *, factory_host: str | None = None, ssh_host: str | None = None, ssh_port: int | None = None
) -> str:
    """The policy applied when a sandbox is created.

    ``factory_host`` optionally allows the Factory's token endpoint; the GitHub credential helper reaches only the
    Factory Host's public origin. When a factory-repository launch receives the Factory Host Connection, ``ssh_host``
    and ``ssh_port`` add one native-TCP rule for ``ssh`` and ``scp`` to that endpoint (ADR 0220). The App private key
    and the GitHub token never enter the policy or the image.
    """
    text = (SHARED_DIR / POLICY_NAME).read_text(encoding="utf-8")
    blocks = []
    host = _policy_host(factory_host)
    if host is not None:
        blocks.append(_POLICY_TAIL % {"host": host})
    ssh = _policy_hostname(ssh_host)
    if ssh is not None and isinstance(ssh_port, int) and not isinstance(ssh_port, bool) and 1 <= ssh_port <= 65535:
        blocks.append(_POLICY_SSH_TAIL % {"host": ssh, "port": ssh_port})
    if not blocks:
        return text
    return text.rstrip("\n") + "".join("\n\n" + block.strip("\n") for block in blocks) + "\n"


def _policy_hostname(value: str | None) -> str | None:
    if not value:
        return None
    host = value.strip()
    if not host or any(character.isspace() for character in host) or "#" in host or ":" in host:
        return None
    return host


def _policy_host(origin: str | None) -> str | None:
    if not origin:
        return None
    parsed = urlsplit(origin)
    if parsed.scheme != "https" or not parsed.hostname:
        return None
    return parsed.hostname


__all__ = [
    "DEFAULT_LAYERS",
    "PUBLISHED_REPOSITORY",
    "SANDBOX_HOME",
    "SANDBOX_UID",
    "build_context",
    "dockerfile",
    "environment_fingerprint",
    "local_image_tag",
    "policy_text",
    "published_repository",
    "published_tag",
    "resolve_owner",
]
