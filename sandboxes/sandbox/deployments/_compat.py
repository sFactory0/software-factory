"""Dashboard/backend compatibility and maintenance-safe usage-route checks."""

from __future__ import annotations

from collections.abc import Callable

import httpx

# Read-only Factory Backend routes the Factory Dashboard depends on across releases.
CONTRACT_PATHS = (
    "/api/version",
    "/api/profiles",
    "/api/providers",
    "/api/launch-options",
    "/api/sandboxes",
    "/api/apps",
    "/api/snapshots",
    "/api/quotas",
    "/api/github/repos",
    "/api/decisions",
    "/api/projects",
)


def verify_dashboard_backend_contract(
    origin: str,
    auth: tuple[str, str],
    *,
    get: Callable[..., httpx.Response] | None = None,
) -> None:
    """Checks the target Factory Backend still answers the read contract the published dashboard uses."""
    send = get or httpx.get
    base = origin.rstrip("/")
    for path in CONTRACT_PATHS:
        response = send(f"{base}{path}", auth=auth, timeout=20, follow_redirects=False)
        if response.status_code != 200:
            raise RuntimeError(
                f"Factory Backend compatibility check failed for {path} (HTTP {response.status_code})."
            )


def verify_usage_route(
    origin: str,
    auth: tuple[str, str],
    *,
    get: Callable[..., httpx.Response] | None = None,
) -> None:
    """Proves the public /api/t3-usage/* route reaches the Factory Backend while admission is closed."""
    send = get or httpx.get
    response = send(f"{origin.rstrip('/')}/api/t3-usage/status", auth=auth, timeout=20, follow_redirects=False)
    if response.status_code != 200:
        raise RuntimeError(
            f"Public usage route check failed (HTTP {response.status_code}). "
            "Check the Caddy /api/t3-usage/* route."
        )
    try:
        payload = response.json()
    except ValueError as exc:
        raise RuntimeError("Public usage route check returned invalid JSON.") from exc
    if not isinstance(payload, dict):
        raise RuntimeError("Public usage route check returned an unexpected payload.")
