"""Mint the one repository-scoped Factory API credential a Development Sandbox receives."""

from __future__ import annotations

import base64
import json
import os
import urllib.error
import urllib.request

from sandbox.config import resolve_factory_endpoint


def _remote_credential(endpoint: str, repository: str, username: str, password: str) -> str | None:
    auth = base64.b64encode(f"{username}:{password}".encode("utf-8")).decode("ascii")
    request = urllib.request.Request(
        f"{endpoint.rstrip('/')}/api/sandbox-credentials",
        data=json.dumps(
            {"repository": repository, "actions": ["project-records"]}
        ).encode("utf-8"),
        headers={
            "Authorization": f"Basic {auth}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            body = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, urllib.error.HTTPError, OSError, ValueError):
        return None
    credential = body.get("credential") if isinstance(body, dict) else None
    return str(credential) if credential else None


def mint_launch_credential(
    repository: str | None, config: dict[str, str]
) -> dict[str, str]:
    """Return the launch variables for a repository-scoped credential, or an empty map.

    A launch never fails because a credential could not be issued: the sandbox then simply cannot use the
    Project Record API, which is safer than falling back to the operator's Dashboard password.
    """
    if not repository:
        return {}
    endpoint = resolve_factory_endpoint(config)
    if not endpoint:
        return {}
    credential: str | None = None
    if os.environ.get("FACTORY_BACKEND_LOCAL") == "1":
        try:
            from ._store import default_sandbox_credential_store

            credential_id, secret = default_sandbox_credential_store().issue(repository)
            credential = f"{credential_id}.{secret}"
        except Exception:  # noqa: BLE001 - a missing credential must not block a launch
            credential = None
    else:
        username = (config.get("WEB_UI_USERNAME") or "").strip()
        password = (config.get("WEB_UI_PASSWORD") or "").strip()
        if username and password:
            credential = _remote_credential(endpoint, repository, username, password)
    if not credential:
        return {}
    return {"FACTORY_API_TOKEN": credential, "FACTORY_API_URL": endpoint.rstrip("/")}
