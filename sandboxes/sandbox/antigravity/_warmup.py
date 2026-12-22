"""Launch-time Antigravity model warm-up (ADR 0240): one dummy query per account so T3 lists Gemini Helium."""

from __future__ import annotations

from importlib.resources import files
import json
from typing import Any, Callable

_EXEC_TIMEOUT_SECS = 480


def _source() -> str:
    return files("shared").joinpath("antigravity_warmup.py").read_text(encoding="utf-8")


def warm_up_on_launch(sandbox: Any, log: Callable[[str], None]) -> None:
    """Best-effort after T3 is ready: a warm-up failure is logged and never fails the launch."""
    try:
        proc = sandbox.exec("python3", "-c", _source(), timeout=_EXEC_TIMEOUT_SECS)
        output = proc.stdout.read()
        proc.wait()
        accounts = json.loads(output.strip().splitlines()[-1]).get("accounts") or []
    except Exception as exc:
        log(f"⚠️ Antigravity model warm-up was not run: {type(exc).__name__}")
        return
    if not accounts:
        log("ℹ️ Antigravity model warm-up: no enabled Antigravity account")
        return
    listed = sum(1 for row in accounts if row.get("helium_listed"))
    log(f"✨ Antigravity model warm-up: gemini-helium listed on {listed} of {len(accounts)} accounts")
    for row in accounts:
        if not row.get("ok") or not row.get("helium_listed"):
            log(f"⚠️ {row.get('instance')}: {row.get('message')}")
