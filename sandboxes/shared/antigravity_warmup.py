"""Warm each enabled Antigravity account's T3 model list with one short dummy query (ADR 0240).

T3 refreshes an Antigravity account's model list only after a query on that account. This script runs inside a
Development Sandbox once T3 is ready: for each enabled Antigravity instance it names a model the cache already lists
and sends "Reply hi only. Do not use tools." in a small project of its own. It prints one JSON line. Failures are
reported in that line and never raised, so the launch that runs it is never failed by it.
"""

from __future__ import annotations

import json
import os
import subprocess
from typing import Any, Callable

T3_HOME = "/root/.t3"
WARMUP_DIR = "/root/factory-warmup"
PROJECT_TITLE = "Factory warm-up"
PROMPT = "Reply hi only. Do not use tools."
PREFERRED_SLUG = "gemini-helium"
QUERY_TIMEOUT_SECS = 150

Runner = Callable[..., Any]


def _read_json(path: str) -> dict[str, Any]:
    try:
        with open(path, encoding="utf-8") as fp:
            data = json.load(fp)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _antigravity_instances(t3_home: str) -> list[str]:
    settings = _read_json(os.path.join(t3_home, "userdata", "settings.json"))
    instances = settings.get("providerInstances") or {}
    return [
        instance_id
        for instance_id, cfg in instances.items()
        if isinstance(cfg, dict) and cfg.get("driver") == "antigravity" and cfg.get("enabled", True)
    ]


def _listed_models(instance_id: str, t3_home: str) -> list[dict[str, Any]]:
    cache = _read_json(os.path.join(t3_home, "caches", f"{instance_id}.json"))
    return [row for row in cache.get("models") or [] if isinstance(row, dict) and row.get("slug")]


def _choose_slug(models: list[dict[str, Any]]) -> str | None:
    """A slug the account already lists: Gemini Helium if listed, else its own default, else its first entry."""
    slugs = [row["slug"] for row in models]
    if PREFERRED_SLUG in slugs:
        return PREFERRED_SLUG
    default = next((row["slug"] for row in models if row.get("isDefault")), None)
    return default or (slugs[0] if slugs else None)


def _ensure_project(t3_home: str, warmup_dir: str, run: Runner) -> None:
    """Create the warm-up folder and register it as a T3 project. A repeat add is reported by T3 and ignored here."""
    os.makedirs(warmup_dir, exist_ok=True)
    if not os.path.isdir(os.path.join(warmup_dir, ".git")):
        run(["git", "init", "-q", warmup_dir], capture_output=True, text=True, timeout=60)
    run(
        ["t3", "project", "add", "--base-dir", t3_home, "--title", PROJECT_TITLE, warmup_dir],
        capture_output=True, text=True, timeout=60,
    )


def _query(instance_id: str, slug: str, t3_home: str, warmup_dir: str, run: Runner) -> tuple[bool, str]:
    command = [
        "t3", "thread", "start", warmup_dir, PROMPT, "--base-dir", t3_home, "--provider", instance_id,
        "--model", slug, "--option", "thought_level=low", "--title", "Antigravity model warm-up", "--wait", "--json",
    ]
    try:
        completed = run(command, capture_output=True, text=True, timeout=QUERY_TIMEOUT_SECS)
    except (OSError, subprocess.SubprocessError) as exc:
        return False, f"query did not run ({type(exc).__name__})"
    if completed.returncode != 0:
        return False, f"query exited with code {completed.returncode}"
    return True, "query completed"


def main(t3_home: str = T3_HOME, warmup_dir: str = WARMUP_DIR, run: Runner = subprocess.run) -> dict[str, Any]:
    instances = _antigravity_instances(t3_home)
    if not instances:
        return {"accounts": []}
    try:
        _ensure_project(t3_home, warmup_dir, run)
    except (OSError, subprocess.SubprocessError):
        pass  # each query still runs and reports its own failure
    accounts = []
    for instance_id in instances:
        slug = _choose_slug(_listed_models(instance_id, t3_home))
        if slug is None:
            accounts.append({"instance": instance_id, "ok": False, "helium_listed": False,
                             "message": "no model list in the T3 cache yet"})
            continue
        ok, message = _query(instance_id, slug, t3_home, warmup_dir, run)
        listed_after = [row["slug"] for row in _listed_models(instance_id, t3_home)]
        accounts.append({"instance": instance_id, "ok": ok, "helium_listed": PREFERRED_SLUG in listed_after,
                         "message": message})
    return {"accounts": accounts}


if __name__ == "__main__":
    print(json.dumps(main()))
