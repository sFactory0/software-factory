#!/usr/bin/env python3
"""Git credential helper for one launch's scoped GitHub App access (ADR 0202).

Git invokes this as `git-credential-factory get`. The sandbox holds a clean
endpoint in `FACTORY_GITHUB_TOKEN_URL` and the launch capability in
`FACTORY_GITHUB_CAPABILITY`; this helper exchanges the capability through the
shared client (`factory_github_access`, also used by `gh`) for a short-lived
installation token every time Git asks and never writes the token to disk.
Without the URL it prints nothing, so the next configured helper (the `gh`
helper Modal uses) still applies.
"""

from __future__ import annotations

import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:  # installed beside factory_github_access.py; tests load it by path
    sys.path.insert(0, _HERE)

from factory_github_access import AccessError, configured_access, issue_token  # noqa: E402


def main(argv: list[str]) -> int:
    operation = argv[1] if len(argv) > 1 else "get"
    if operation != "get":
        return 0
    try:
        access = configured_access()
        if access is None:
            return 0
        token = issue_token(*access)
    except AccessError as exc:
        _fail(str(exc))
        return 1
    sys.stdout.write("username=x-access-token\n")
    sys.stdout.write(f"password={token}\n")
    return 0


def _fail(message: str) -> None:
    # Never print the capability or a token: both are credentials.
    sys.stderr.write(f"factory: {message}\n")


if __name__ == "__main__":
    sys.exit(main(sys.argv))
