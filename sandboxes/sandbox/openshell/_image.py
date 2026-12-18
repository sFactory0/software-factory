"""The shared Development Sandbox environment image and its OpenShell policy (ADR 0201).

The image is built from the same Image Manifest for both backends; this module
keeps the OpenShell-facing names and the runtime filesystem/network policy.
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


def policy_text(*, factory_host: str | None = None) -> str:
    """The policy applied when a sandbox is created, optionally allowing the Factory's token endpoint.

    The GitHub credential helper reaches only the Factory Host's public origin. The capability URL it
    carries names one launch and one repository; the App private key and the GitHub token never enter
    the policy or the image.
    """
    text = (SHARED_DIR / POLICY_NAME).read_text(encoding="utf-8")
    host = _policy_host(factory_host)
    if host is None:
        return text
    return text.rstrip("\n") + (_POLICY_TAIL % {"host": host})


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
]
