"""Point the Preview hostname at one Preview deployment with ``vercel alias set`` (ADR 0203).

The Preview Factory dashboard is served at ``preview.<APPS_BASE_DOMAIN>``. A Preview
release uploads with ``vercel deploy --environment=preview`` (``_source.py``); this
module then aliases that deployment to the stable hostname. The outcome is a plain
record so a checkpoint can keep it. Nothing here reads the environment for the domain,
and no caller is wired to a job yet.
"""

from __future__ import annotations

import os
import re
import subprocess
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from sandbox.vercel._service import VercelError
from sandbox.vercel._source import _safe, cli_command

PREVIEW_LABEL = "preview"
_TIMEOUT_SECONDS = 300
_HOSTNAME = re.compile(
    r"(?=.{1,253}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
)


@dataclass(frozen=True)
class AliasResult:
    """One alias attempt. ``state`` is ``aliased``, ``failed``, or ``uncertain`` (a timeout)."""

    alias: str
    deployment: str
    state: str
    detail: str | None = None

    def as_record(self) -> dict[str, str | None]:
        """The JSON-ready form a checkpoint stores."""
        return {"alias": self.alias, "deployment": self.deployment, "state": self.state, "detail": self.detail}


def preview_alias(apps_base_domain: str) -> str:
    """The Preview hostname, ``preview.<APPS_BASE_DOMAIN>``."""
    base = apps_base_domain.strip().lower().rstrip(".")
    if not _HOSTNAME.fullmatch(base):
        raise VercelError("APPS_BASE_DOMAIN must be a bare domain name to name the Preview alias.", status=400)
    return f"{PREVIEW_LABEL}.{base}"


def _deployment_host(value: str) -> str:
    """A Vercel deployment hostname, accepting an optional scheme and no path."""
    text = value.strip().rstrip("/")
    for scheme in ("https://", "http://"):
        if text.lower().startswith(scheme):
            text = text[len(scheme):]
            break
    host = text.lower()
    if not _HOSTNAME.fullmatch(host):
        raise VercelError("The Preview deployment URL must be a bare Vercel deployment hostname.", status=400)
    return host


def set_preview_alias(
    deployment: str,
    apps_base_domain: str,
    token: str,
    *,
    scope: str | None = None,
    runner: Callable[..., subprocess.CompletedProcess] = subprocess.run,
    environment: Mapping[str, str] | None = None,
) -> AliasResult:
    """Run ``vercel alias set <deployment> preview.<APPS_BASE_DOMAIN>`` and report the outcome.

    The token travels in the child environment, never argv. A CLI failure is returned as
    ``failed`` with redacted output; only invalid input raises.
    """
    alias = preview_alias(apps_base_domain)
    host = _deployment_host(deployment)
    command = [*cli_command(), "alias", "set", host, alias]
    if scope:
        command += ["--scope", scope]
    env = {
        **dict(environment if environment is not None else os.environ),
        "VERCEL_TOKEN": token,
        "CI": "1",
        "VERCEL_TELEMETRY_DISABLED": "1",
    }
    try:
        result = runner(command, env=env, capture_output=True, text=True, timeout=_TIMEOUT_SECONDS, check=False)
    except subprocess.TimeoutExpired:
        return AliasResult(
            alias, host, "uncertain",
            f"The Vercel CLI timed out after {_TIMEOUT_SECONDS}s; check the alias on Vercel before retrying.",
        )
    if result.returncode != 0:
        detail = _safe((result.stderr or "") + "\n" + (result.stdout or ""), token)
        return AliasResult(alias, host, "failed", detail or "The Vercel CLI exited without a message.")
    return AliasResult(alias, host, "aliased")
