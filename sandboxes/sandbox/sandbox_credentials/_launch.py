"""Mint the Factory API credential a Development Sandbox receives at launch and on snapshot resume."""

from __future__ import annotations

import base64
import json
import os
import urllib.error
import urllib.request
from collections.abc import Callable

from sandbox.config import resolve_factory_endpoint
from sandbox.provenance import factory_repository_identity, is_factory_repository

# Contract section 1: every Modal Development Sandbox may submit Agent Feedback, and a repository launch also reads
# its repository environment records. A standalone launch has no Target Repository, so its credential is feedback-only.
_REPOSITORY_ACTIONS: tuple[str, ...] = ("project-records", "agent-feedback")
_FEEDBACK_ACTIONS: tuple[str, ...] = ("agent-feedback",)
# ADR 0234: run-project reads the Factory Test User through this action. Factory-repository sandboxes never run
# run-project, so they receive no such action.
_FACTORY_TEST_USER_ACTION = "factory-test-user"


def _launch_actions(repository: str | None, config: dict[str, str]) -> tuple[str, ...]:
    if repository and is_factory_repository(repository, factory_repository_identity(config.get("GH_ORG_NAME"))):
        return _REPOSITORY_ACTIONS
    base = _REPOSITORY_ACTIONS if repository else _FEEDBACK_ACTIONS
    return (*base, _FACTORY_TEST_USER_ACTION)


def _remote_credential(
    endpoint: str, repository: str | None, actions: tuple[str, ...], username: str, password: str
) -> str | None:
    auth = base64.b64encode(f"{username}:{password}".encode("utf-8")).decode("ascii")
    request = urllib.request.Request(
        f"{endpoint.rstrip('/')}/api/sandbox-credentials",
        data=json.dumps(
            {"repository": repository, "actions": list(actions)}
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


def _issue(
    repository: str | None, actions: tuple[str, ...], endpoint: str, config: dict[str, str]
) -> str | None:
    """Issue from the Factory Host's own store, or ask the Factory Backend over HTTP with the operator login."""
    if os.environ.get("FACTORY_BACKEND_LOCAL") == "1":
        from ._store import default_sandbox_credential_store

        credential_id, secret = default_sandbox_credential_store().issue(repository, actions)
        return f"{credential_id}.{secret}"
    username = (config.get("WEB_UI_USERNAME") or "").strip()
    password = (config.get("WEB_UI_PASSWORD") or "").strip()
    if not (username and password):
        return None
    return _remote_credential(endpoint, repository, actions, username, password)


def _unissued(warn: Callable[[str], None] | None, scope: str, reason: str) -> dict[str, str]:
    """Name what is missing and by which scope, never its value; the launch then proceeds without it."""
    if warn is not None:
        warn(
            f"⚠️ Factory API credential not issued for {scope}: {reason}. "
            "The sandbox launches without FACTORY_API_URL and FACTORY_API_TOKEN."
        )
    return {}


def mint_launch_credential(
    repository: str | None, config: dict[str, str], *, warn: Callable[[str], None] | None = None
) -> dict[str, str]:
    """Return the launch variables for this sandbox's Factory API credential, or an empty map.

    A repository launch passes its resolved ``owner/name``; a standalone launch passes None and receives a
    feedback-only credential. A launch never fails because a credential could not be issued: it proceeds without
    the variables, and ``warn`` receives one line naming what is missing. The sandbox then cannot use the Project
    Record API or submit Agent Feedback, which is safer than falling back to the operator's Dashboard password.
    """
    scope = "project records and agent feedback" if repository else "agent feedback"
    actions = _launch_actions(repository, config)
    try:
        endpoint = resolve_factory_endpoint(config)
    except Exception:  # noqa: BLE001 - a launch never fails for want of a credential
        endpoint = ""
    if not endpoint:
        return _unissued(warn, scope, "no Factory API endpoint is configured")
    try:
        credential = _issue(repository or None, actions, endpoint, config)
    except Exception:  # noqa: BLE001 - a missing credential must not block a launch
        credential = None
    if not credential:
        return _unissued(warn, scope, "no credential was returned")
    return {"FACTORY_API_TOKEN": credential, "FACTORY_API_URL": endpoint.rstrip("/")}
