"""Prove that public writer traffic reaches the Factory Backend, not the dashboard login gate.

Caddy routes `/api/t3-usage/*` directly to the Factory Backend because sandboxes authenticate
with a writer-scoped Bearer token, not the dashboard's Basic Auth. A deployment can otherwise
succeed while that route is stale: the same request reaches the Next.js dashboard instead and
gets 401 before any usage write can land. Callers pass the Factory Host API origin that sandboxes
use; a Vercel-hosted apex refuses these routes by design. This canary uses only public URL requests and the
existing management/token and upload contracts, so a routing regression fails the deployment.
"""

from __future__ import annotations

import secrets

import httpx


class UsageIngressError(RuntimeError):
    """Raised when the public usage API does not reach the Factory Backend."""


def _status(response: httpx.Response) -> str:
    return _decode(response).strip()[:200]


def _decode(response: httpx.Response) -> str:
    try:
        return response.text
    except Exception:  # noqa: BLE001 - diagnostics must never hide the status
        return ""


def verify_public_usage(
    origin: str,
    auth: tuple[str, str],
    *,
    timeout: float = 20.0,
) -> None:
    """Mint a writer token publicly, read the manifest, and probe the upload authorization contract.

    The upload probe deliberately sends an invalid JSON body: the Factory Backend answers 400
    after accepting the Bearer token, while a request routed to the dashboard's Basic Auth gate
    answers 401. No usage file is written.
    """
    base = origin.rstrip("/")
    writer_id = f"deployment-canary-{secrets.token_hex(8)}"
    token_response = httpx.post(
        f"{base}/api/t3-usage/tokens",
        auth=auth,
        json={"writer_id": writer_id, "ttl": 60},
        timeout=timeout,
        follow_redirects=False,
    )
    if token_response.status_code != 200:
        raise UsageIngressError(
            "Public T3 usage token request failed "
            f"(HTTP {token_response.status_code}): {_status(token_response)}"
        )
    try:
        credentials = token_response.json()
        token = credentials.get("T3_USAGE_TOKEN")
    except (ValueError, AttributeError):
        token = None
    if not isinstance(token, str) or not token:
        raise UsageIngressError(
            "Public T3 usage token response did not include a bearer token."
        )

    headers = {"Authorization": f"Bearer {token}"}
    manifest = httpx.get(
        f"{base}/api/t3-usage/manifest",
        headers=headers,
        timeout=timeout,
        follow_redirects=False,
    )
    if manifest.status_code != 200:
        raise UsageIngressError(
            "Public T3 usage manifest did not reach the Factory Backend "
            f"(HTTP {manifest.status_code}): {_status(manifest)}. "
            "Check the Caddy /api/t3-usage/* route."
        )
    try:
        body = manifest.json()
    except ValueError:
        raise UsageIngressError(
            "Public T3 usage manifest returned invalid JSON."
        ) from None
    if (
        not isinstance(body, dict)
        or body.get("layout") != "records-1"
        or not isinstance(body.get("files"), list)
    ):
        raise UsageIngressError(
            "Public T3 usage manifest returned an unexpected payload."
        )

    probe = httpx.put(
        f"{base}/api/t3-usage/files/cache/deltas/{writer_id}.json",
        headers={**headers, "Content-Type": "application/json"},
        content=b"{",
        timeout=timeout,
        follow_redirects=False,
    )
    if probe.status_code != 400:
        raise UsageIngressError(
            "Public T3 usage upload contract failed "
            f"(HTTP {probe.status_code}): {_status(probe)}. "
            "Expected the Factory Backend to reject the invalid canary body with 400."
        )


__all__ = ["UsageIngressError", "verify_public_usage"]
