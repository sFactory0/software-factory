"""Exchange a Development Sandbox's Launch Capability for a one-repository GitHub token (ADR 0202, ADR 0219).

`git-credential-factory` (Git) and `gh` (the GitHub CLI wrapper) both use this module, so they post the
capability to the same endpoint, fail the same way, and never write the token to disk. The sandbox never
holds the App key or a broad token. Standard library only: the image has no package for it.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request

ENDPOINT_ENV = "FACTORY_GITHUB_TOKEN_URL"
CAPABILITY_ENV = "FACTORY_GITHUB_CAPABILITY"
TIMEOUT_SECONDS = 20


class AccessError(RuntimeError):
    """Why this sandbox cannot obtain GitHub access. The message is safe to print: it never holds a secret."""


def configured_access() -> tuple[str, str] | None:
    """The (endpoint, capability) this launch was given, or None when no endpoint is configured.

    With no endpoint the next credential source applies, as before. Once an endpoint is set it must be HTTPS
    and carry a capability; anything else fails closed.
    """
    endpoint = (os.environ.get(ENDPOINT_ENV) or "").strip()
    if not endpoint:
        return None
    capability = (os.environ.get(CAPABILITY_ENV) or "").strip()
    parsed = urllib.parse.urlsplit(endpoint)
    if parsed.scheme != "https" or not parsed.hostname or not capability:
        raise AccessError("GitHub access is configured incorrectly for this sandbox.")
    return endpoint, capability


def _http_error_detail(exc: urllib.error.HTTPError) -> str:
    """A bounded single-line safe detail from the Factory token endpoint, or empty text."""
    try:
        raw = exc.read(4096)
        payload = json.loads(raw.decode("utf-8"))
    except (OSError, ValueError, AttributeError, TypeError):
        return ""
    detail = payload.get("detail") if isinstance(payload, dict) else ""
    if not isinstance(detail, str):
        return ""
    return " ".join(detail.split())[:500]


def issue_token(endpoint: str, capability: str) -> str:
    """Post the capability and return a fresh installation token. The caller keeps it in memory only."""
    request = urllib.request.Request(
        endpoint,
        data=json.dumps({"credential": capability}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = _http_error_detail(exc)
        raise AccessError(detail or "Factory could not issue GitHub access for this sandbox.") from None
    except (urllib.error.URLError, OSError, ValueError):
        raise AccessError("Factory could not issue GitHub access for this sandbox.") from None
    token = str(payload.get("token") or "") if isinstance(payload, dict) else ""
    if not token:
        raise AccessError("Factory returned no GitHub access token for this sandbox.")
    return token
