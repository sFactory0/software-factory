"""The one check for "this command is running inside a project's sandbox", shared by the commands that refuse to."""

from __future__ import annotations

import os
from collections.abc import Mapping


def inside_sandbox(environ: Mapping[str, str] | None = None) -> bool:
    """True when the process runs in a Modal sandbox, which sets SANDBOX_NAME."""
    return bool((os.environ if environ is None else environ).get("SANDBOX_NAME"))


__all__ = ["inside_sandbox"]
