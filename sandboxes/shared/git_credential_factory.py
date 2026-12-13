#!/usr/bin/env python3
"""Git credential helper for one launch's scoped GitHub App access (ADR 0202).

Git invokes this as `git-credential-factory get`. The sandbox holds a clean
endpoint in `FACTORY_GITHUB_TOKEN_URL` and the launch capability in
`FACTORY_GITHUB_CAPABILITY`; this helper posts the capability for a short-lived
installation token every time Git asks and never writes the token to disk.
Without the URL it prints nothing, so the next configured helper (the `gh`
helper Modal uses) still applies.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request


def main(argv: list[str]) -> int:
    operation = argv[1] if len(argv) > 1 else "get"
    if operation != "get":
        return 0
    endpoint = (os.environ.get("FACTORY_GITHUB_TOKEN_URL") or "").strip()
    if not endpoint:
        return 0
    capability = (os.environ.get("FACTORY_GITHUB_CAPABILITY") or "").strip()
    parsed = urllib.parse.urlsplit(endpoint)
    if parsed.scheme != "https" or not parsed.hostname or not capability:
        _fail("GitHub access is configured incorrectly for this sandbox.")
        return 1
    request = urllib.request.Request(
        endpoint,
        data=json.dumps({"credential": capability}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (urllib.error.HTTPError, urllib.error.URLError, OSError, ValueError):
        _fail("Factory could not issue GitHub access for this sandbox.")
        return 1
    token = str(payload.get("token") or "") if isinstance(payload, dict) else ""
    if not token:
        _fail("Factory returned no GitHub access token for this sandbox.")
        return 1
    sys.stdout.write("username=x-access-token\n")
    sys.stdout.write(f"password={token}\n")
    return 0


def _fail(message: str) -> None:
    # Never print the capability or a token: both are credentials.
    sys.stderr.write(f"factory: {message}\n")


if __name__ == "__main__":
    sys.exit(main(sys.argv))
