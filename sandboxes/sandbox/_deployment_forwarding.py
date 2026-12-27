"""Factory Backend's authenticated forwarding interface to Deployment Backend."""

import os
import re
from urllib.parse import urlparse

from fastapi import HTTPException
import httpx

from sandbox.backend_addresses import deployment_backend_origin


def is_unconfigured_local_factory() -> bool:
    """A Local Factory (`pnpm run dev`, ADR 0131) with no Deployment Backend to forward to."""
    return os.environ.get("FACTORY_LOCAL_FACTORY") == "1" and not os.environ.get("DEPLOYMENT_BACKEND_URL")


def _kind_names() -> str:
    # Imported here: the kind modules import this module, so a module-level import would be circular.
    from sandbox.deployments._kinds import DEPLOY_KINDS

    return "|".join(kind.name for kind in DEPLOY_KINDS)


def forward_deployment(path: str, *, method: str = "GET", payload=None):
    """Preserves public deployment routes without exposing a remote state RPC."""
    if not re.fullmatch(rf"/api/({_kind_names()})/deploy(?:/[A-Za-z0-9_-]+(?:/retry)?)?", path):
        raise HTTPException(400, "Invalid deployment path")
    if is_unconfigured_local_factory():
        raise HTTPException(
            503,
            "No Factory Host configured. A Local Factory does not deploy; bootstrap a Factory Host with the CLI to deploy.",
        )
    origin = deployment_backend_origin()
    parsed = urlparse(origin)
    if parsed.scheme not in ("http", "https") or not parsed.netloc or parsed.path or parsed.query or parsed.fragment:
        raise HTTPException(503, "DEPLOYMENT_BACKEND_URL must be an HTTP origin")
    auth = (os.environ.get("WEB_UI_USERNAME", ""), os.environ.get("WEB_UI_PASSWORD", ""))
    if not all(auth):
        raise HTTPException(503, "Deployment authentication is not configured")
    try:
        response = httpx.request(method, origin + path, auth=auth, json=payload, timeout=30)
    except httpx.HTTPError as exc:
        raise HTTPException(502, "Could not connect to Deployment Backend") from exc
    try:
        data = response.json()
    except ValueError as exc:
        raise HTTPException(502, "Deployment Backend returned an invalid response") from exc
    if not response.is_success:
        detail = data.get("detail", "Deployment Backend request failed") if isinstance(data, dict) else "Deployment Backend request failed"
        raise HTTPException(response.status_code, detail)
    return data
