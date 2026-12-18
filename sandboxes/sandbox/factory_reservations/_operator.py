"""One reservation ledger operation, run inside the Deployment Backend worker image (ADR 0188).

The caller on a factory-repository Development Sandbox sends one JSON request on stdin, so tokens never appear in a command line or process list. The
response is one JSON line on stdout: `{"ok": true, "result": ...}` or `{"ok": false, "code": ..., "error": ...}`.
"""

from __future__ import annotations

import json
import sys
from typing import TextIO

from ._ledger import ReservationError, ReservationLedger

OPERATIONS = frozenset({"acquire", "renew", "release", "takeover", "verify", "status", "check"})


def handle(request: dict, ledger: ReservationLedger) -> dict:
    operation = request.get("op")
    if operation not in OPERATIONS:
        raise ValueError(f"Unknown reservation operation {operation!r}.")
    fields = {key: value for key, value in request.items() if key != "op"}
    return getattr(ledger, operation)(**fields)


def main(stdin: TextIO | None = None, stdout: TextIO | None = None, ledger: ReservationLedger | None = None) -> int:
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    try:
        request = json.loads(stdin.read() or "{}")
        if not isinstance(request, dict):
            raise ValueError("The reservation request must be a JSON object.")
        payload = {"ok": True, "result": handle(request, ledger or ReservationLedger())}
    except ReservationError as exc:
        payload = {"ok": False, "code": exc.code, "error": str(exc), "holders": exc.holders}
    except (TypeError, ValueError) as exc:
        payload = {"ok": False, "code": "invalid", "error": str(exc)}
    print(json.dumps(payload, sort_keys=True), file=stdout, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
