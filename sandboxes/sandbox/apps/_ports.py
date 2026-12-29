"""Ports already listening inside a sandbox, so Factory App dev ports skip them (ADR 0121)."""

from __future__ import annotations

import re
from typing import Any

LISTENING_PORTS_CMD = ("sh", "-c", "ss -ltnH 2>/dev/null || netstat -ltn 2>/dev/null")
_LOCAL_PORT = re.compile(r":(\d+)\s")


def listening_ports(sb: Any) -> frozenset[int]:
    """Returns TCP ports with a listener inside the sandbox; empty when it cannot be probed."""
    try:
        proc = sb.exec(*LISTENING_PORTS_CMD)
        output = proc.stdout.read()
        proc.wait()
    except Exception:
        return frozenset()
    found = (_LOCAL_PORT.search(line) for line in str(output).splitlines())
    return frozenset(int(match.group(1)) for match in found if match)
