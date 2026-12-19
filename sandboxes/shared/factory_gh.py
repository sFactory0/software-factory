#!/usr/bin/env python3
"""The `gh` command for a Development Sandbox, running with its launch's one-repository access (ADR 0202, ADR 0219).

Installed as `/usr/local/bin/gh`, ahead of the pinned official `/usr/bin/gh` release it runs. When the sandbox holds a
Launch Capability, this wrapper exchanges it for an installation token and replaces itself with the real
binary. The token enters only that child's environment: no shell profile, saved `gh` login or file receives
it, and the capability is left out of the child. Without a capability the real binary runs unchanged. A
configured capability that cannot be exchanged stops the command rather than running it unauthenticated.
"""

from __future__ import annotations

import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:  # installed beside factory_github_access.py; tests load it by path
    sys.path.insert(0, _HERE)

from factory_github_access import CAPABILITY_ENV, ENDPOINT_ENV, AccessError, configured_access, issue_token  # noqa: E402

REAL_GH = "/usr/bin/gh"


def main(argv: list[str]) -> int:
    try:
        access = configured_access()
        token = issue_token(*access) if access else None
    except AccessError as exc:
        sys.stderr.write(f"factory: {exc}\n")
        return 1
    env = dict(os.environ)
    env.pop(ENDPOINT_ENV, None)
    env.pop(CAPABILITY_ENV, None)
    if token:
        env["GH_TOKEN"] = token
    try:
        os.execve(REAL_GH, ["gh", *argv[1:]], env)
    except OSError as exc:
        sys.stderr.write(f"factory: the GitHub CLI could not start ({exc.strerror}).\n")
        return 127
    return 0  # not reached: execve replaces this process


if __name__ == "__main__":
    sys.exit(main(sys.argv))
