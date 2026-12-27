"""The identity a Factory Host stack declares at startup: its instance role and its data directory (issue #765).

Every stack sets FACTORY_INSTANCE_ROLE and FACTORY_DATA_DIR explicitly, and nothing defaults either one. A stack
that omits one refuses to start, so a process can never open another factory's factory.db by accident.
The data directories below are declared once; reservation scopes and host deployment commands read the same values.
"""

from __future__ import annotations

from collections.abc import Mapping
import os
from pathlib import Path

INSTANCE_ROLES: tuple[str, ...] = ("live", "staging")

# The Production Factory keeps its current directory until the operator cutover (issue #765, decisions 9 and 10).
PRODUCTION_DATA_DIR = "/opt/sandbox-dashboard/.data"
# The directory the Production Factory moves to at cutover. It is recorded now so reservation scopes already cover it.
PRODUCTION_CUTOVER_DATA_DIR = "/opt/factory-production/.data"
# The Preview Factory (the ADR 0184 staging stack). Its install directory stays /opt/factory-staging.
PREVIEW_DATA_DIR = "/opt/factory-preview/.data"


def _environment(environ: Mapping[str, str] | None) -> Mapping[str, str]:
    return os.environ if environ is None else environ


def require_instance_role(environ: Mapping[str, str] | None = None) -> str:
    """The declared role, `live` or `staging`. Unset or unknown values are refused, never defaulted."""
    raw = (_environment(environ).get("FACTORY_INSTANCE_ROLE") or "").strip().lower()
    if not raw:
        raise RuntimeError(
            "Refusing to start: FACTORY_INSTANCE_ROLE is not set. Set it to 'live' (Production Factory) "
            "or 'staging' (Preview Factory) in this stack's .env."
        )
    if raw not in INSTANCE_ROLES:
        raise RuntimeError(
            f"Refusing to start: FACTORY_INSTANCE_ROLE must be one of {', '.join(INSTANCE_ROLES)}; got {raw!r}."
        )
    return raw


def require_data_dir(environ: Mapping[str, str] | None = None) -> Path:
    """The declared data directory holding this stack's factory.db and t3-usage/. Unset values are refused."""
    raw = (_environment(environ).get("FACTORY_DATA_DIR") or "").strip()
    if not raw:
        raise RuntimeError(
            "Refusing to start: FACTORY_DATA_DIR is not set. Set it to this stack's .data directory "
            f"(Production Factory: {PRODUCTION_DATA_DIR}; Preview Factory: {PREVIEW_DATA_DIR}) in its .env."
        )
    return Path(raw).expanduser()


def require_instance_identity(environ: Mapping[str, str] | None = None) -> tuple[str, Path]:
    """Both declared values, checked together, so a server refuses to start unless each is explicit."""
    return require_instance_role(environ), require_data_dir(environ)


def require_preview_identity(environ: Mapping[str, str]) -> None:
    """Refuse to write a Preview Factory .env unless it declares the Preview role and its own data directory (ADR 0212)."""
    role, data_dir = require_instance_identity(environ)
    if role != "staging":
        raise RuntimeError(f"Refusing to deploy the Preview Factory: FACTORY_INSTANCE_ROLE must be 'staging'; got {role!r}.")
    if str(data_dir) != PREVIEW_DATA_DIR:
        raise RuntimeError(
            f"Refusing to deploy the Preview Factory: FACTORY_DATA_DIR must be {PREVIEW_DATA_DIR}; got {str(data_dir)!r}."
        )
