#!/usr/bin/env python3
"""Apply a secret-free Provider Plan to a Development Sandbox home.

The Factory Backend builds the plan from the Provider Registry. This module is the one
interpreter that turns it into the files T3 Code and the agent CLIs read: provider
instances, Antigravity ACP credentials derived from ``ANTIGRAVITY_TOKENS``, and the
OpenCode environment file. Each provider instance it writes is allowed T3 Code usage access (ADR 0156) unless the
operator has denied it there. It runs as root on Modal and as the unprivileged sandbox user
on OpenShell, so every path is relative to ``--home``/``HOME`` and no path outside it is
written.

Each extra account of a launch (``accounts`` in the plan) becomes one more provider instance. Every OpenCode
account gets a ``0600`` ``auth.json`` under its own data home, and an extra account reads its key from
``FACTORY_OPENCODE_ACCOUNTS`` into a ``0600`` file under the home and runs through a wrapper that holds no key.
Provider instance ``environment`` is written in T3 Code's list-of-variables schema; legacy mappings are migrated.

Codex and Claude instances are enabled only when the plan says the Provider is attached and its CLI runtime is
installed; the plan's value overwrites any saved ``enabled``, including on snapshot restore. Favorites for a disabled
Codex or Claude instance are removed because T3 Code's Favorites view does not filter disabled Providers.

The plan never contains a credential value. Credentials arrive in the environment, which
the launcher delivers; this module copies only the values T3's provider drivers need.
"""

from __future__ import annotations

import argparse
import base64
import contextlib
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
from typing import Any
from urllib.parse import quote

try:
    from provider_setup_files import _json, _put_instance, _secure_write, _write_antigravity
except ImportError:  # source checkout: the package import is available instead
    from shared.provider_setup_files import _json, _put_instance, _secure_write, _write_antigravity


def _safe_relative(path: str) -> Path:
    """Reject absolute paths and traversal: a plan may only write under the sandbox home."""
    clean = Path(path)
    if clean.is_absolute() or ".." in clean.parts or not clean.parts:
        raise ValueError(f"Provider Plan path must stay under the sandbox home: {path!r}")
    return clean


def _read_json(path: Path, fallback: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError, OSError):
        return fallback


def _clear_stale_opencode_credentials(db_path: Path) -> None:
    """Clear imported OpenCode Go rows so auth.json wins: T3 checks the credential table first.

    Fail-safe: never creates a database where none exists and never fails provider setup.
    """
    if not db_path.is_file():
        return
    try:
        uri = f"file:{quote(str(db_path.resolve()))}?mode=rw"
        with contextlib.closing(sqlite3.connect(uri, uri=True, timeout=1.0)) as conn:
            with conn:
                columns = {str(row[1]) for row in conn.execute("PRAGMA table_info('credential')")}
                if "integration_id" in columns:
                    conn.execute("DELETE FROM credential WHERE integration_id IN (?, ?)", ("opencode", "opencode-go"))
    except (sqlite3.Error, OSError, ValueError):
        pass


def _write_opencode_auth(data_home: Path, key: str | None) -> None:
    """Write or remove a 0600 auth.json and clear stale OpenCode Go credential rows for that data home."""
    auth_path = data_home / "opencode" / "auth.json"
    if key:
        _secure_write(auth_path, _json({"opencode-go": {"type": "api", "key": key}}))
    else:
        auth_path.unlink(missing_ok=True)
    _clear_stale_opencode_credentials(data_home / "opencode" / "opencode.db")


def _write_opencode(plan: dict[str, Any], settings: dict[str, Any], env: dict[str, str], home: Path) -> None:
    entry = (plan.get("providers") or {}).get("opencode") or {}
    key = env.get("OPENCODE_GO_API_KEY", "").strip()
    env_path = Path(str(plan.get("opencode_env") or home / ".config" / "opencode" / "opencode.env"))
    values = {name: env[name].strip() for name in ("OPENCODE_GO_API_KEY", "EXA_API_KEY", "CONTEXT7_API_KEY") if env.get(name, "").strip()}
    if values:
        _secure_write(env_path, "".join(f"{name}={value}\n" for name, value in values.items()))
    else:
        env_path.unlink(missing_ok=True)
    _write_opencode_auth(home / ".local" / "share", key or None)
    enabled = key and bool(entry.get("enabled", True))
    if enabled:
        _put_instance(settings, "opencode", {
            "driver": "opencode",
            "enabled": True,
            "binaryPath": str(entry.get("binary") or home / ".opencode" / "bin" / "opencode"),
        })
    else:
        current = settings["providerInstances"].get("opencode")
        if isinstance(current, dict):
            current["enabled"] = False


def _write_existing_runtime(settings: dict[str, Any], plan: dict[str, Any], env: dict[str, str], home: Path) -> None:
    providers = plan.get("providers") or {}
    for provider, driver, env_flag, home_env in (
        ("claude", "claudeAgent", "CLAUDE_RUNTIME_INSTALLED", "CLAUDE_CONFIG_DIR"),
        ("codex", "codex", "CODEX_RUNTIME_INSTALLED", "CODEX_HOME"),
    ):
        entry = providers.get(provider) or {}
        configured_home = str(entry.get("home") or env.get(home_env) or "")
        enabled = bool(entry.get("enabled", False)) and bool(env.get(env_flag))
        instance: dict[str, Any] = {"driver": driver, "enabled": enabled}
        if configured_home:
            # T3 and the shared Writing Model both read the attached credential home here.
            instance["homePath"] = configured_home
        profile = env.get(f"{provider.upper()}_PROFILE")
        setup = entry.get("setup") or ("existing" if profile else "managed")
        if setup in {"existing", "managed"}:
            instance["config"] = {"setupMode": setup}
        _put_instance(settings, driver, instance)


# An extra account's instance id: the characters Factory uses for instance ids, so it is safe as a file name.
_INSTANCE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}")
_ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_SECRET_ENV_NAME = re.compile(r"(KEY|TOKEN|SECRET|PASSWORD)", re.IGNORECASE)


def _normalize_instance_environments(settings: dict[str, Any]) -> None:
    """Keep every provider instance ``environment`` in T3 Code's list-of-variables schema.

    T3 Code 0.1.15 parses ``environment`` as an array of ``{name, value}`` entries and rejects
    a mapping with ``SchemaError: Expected array``, which makes every settings read fail. The
    2026-12-30 OpenCode amendment wrote a mapping; migrate it without copying a credential into
    ``settings.json``.
    """
    for instance in settings["providerInstances"].values():
        if not isinstance(instance, dict):
            continue
        environment = instance.get("environment")
        if not isinstance(environment, dict):
            continue
        entries = [
            {"name": name, "value": value}
            for name, value in environment.items()
            if isinstance(name, str) and _ENV_NAME.fullmatch(name)
            and not _SECRET_ENV_NAME.search(name) and isinstance(value, str)
        ]
        if entries:
            instance["environment"] = entries
        else:
            del instance["environment"]


def _account_rows(plan: dict[str, Any], provider: str) -> list[dict[str, Any]]:
    """The extra accounts the plan lists for one Provider. A malformed row or an unsafe instance id is ignored."""
    accounts = plan.get("accounts")
    rows = accounts.get(provider) if isinstance(accounts, dict) else None
    if not isinstance(rows, list):
        return []
    return [
        row for row in rows
        if isinstance(row, dict) and isinstance(row.get("instance_id"), str) and _INSTANCE_ID.fullmatch(row["instance_id"])
    ]


def _write_extra_runtimes(settings: dict[str, Any], plan: dict[str, Any], env: dict[str, str]) -> dict[str, set[str]]:
    """One codex or claude instance per extra account: the primary's enabled gate, and the account's own home."""
    providers = plan.get("providers") or {}
    written: dict[str, set[str]] = {"claudeAgent": set(), "codex": set()}
    for provider, driver, env_flag in (
        ("claude", "claudeAgent", "CLAUDE_RUNTIME_INSTALLED"),
        ("codex", "codex", "CODEX_RUNTIME_INSTALLED"),
    ):
        entry = providers.get(provider) or {}
        enabled = bool(entry.get("enabled", False)) and bool(env.get(env_flag))
        for row in _account_rows(plan, provider):
            home = row.get("home")
            if not isinstance(home, str) or not home:
                continue
            _put_instance(settings, row["instance_id"], {
                "driver": driver,
                "enabled": enabled,
                "displayName": str(row.get("display_name") or row["instance_id"]),
                "homePath": home,
                "config": {"setupMode": "existing"},
            })
            written[driver].add(row["instance_id"])
    return written


def _disable_unlisted_runtime_accounts(settings: dict[str, Any], written: dict[str, set[str]]) -> None:
    """Disable saved Codex and Claude extra instances the current launch did not attach (ADR 0214)."""
    for instance_id, instance in settings["providerInstances"].items():
        if not isinstance(instance, dict):
            continue
        driver = instance.get("driver")
        if driver in written and instance_id != driver and instance_id not in written[driver]:
            instance["enabled"] = False


def _filter_disabled_runtime_favorites(settings: dict[str, Any]) -> None:
    """T3 Code 0.1.15's Favorites view lists saved favorites even for disabled instances; drop them."""
    disabled = {
        instance_id for instance_id, instance in settings["providerInstances"].items()
        if isinstance(instance, dict) and instance.get("driver") in {"claudeAgent", "codex"}
        and not instance.get("enabled")
    }
    favorites = settings.get("favorites")
    if disabled and isinstance(favorites, list):
        settings["favorites"] = [
            entry for entry in favorites
            if not (isinstance(entry, dict) and entry.get("provider") in disabled)
        ]


def _opencode_account_keys(env: dict[str, str]) -> dict[str, str]:
    """The key of each extra OpenCode account, by instance id, from ``FACTORY_OPENCODE_ACCOUNTS``."""
    try:
        parsed = json.loads(env.get("FACTORY_OPENCODE_ACCOUNTS") or "[]")
    except ValueError:
        return {}
    keys: dict[str, str] = {}
    for raw in parsed if isinstance(parsed, list) else []:
        if not isinstance(raw, dict) or not isinstance(raw.get("instance_id"), str):
            continue
        key = str(raw.get("key") or "").strip()
        if key and not re.search(r"[\r\n]", key):  # the key file holds one line
            keys[raw["instance_id"]] = key
    return keys


def _sh_double_quoted(text: str) -> str:
    """A path inside POSIX double quotes: backslash, dollar, backtick and double quote are escaped."""
    return '"' + re.sub(r'(["\\$`])', r"\\\1", text) + '"'


def _account_wrapper(key_file: Path, data_home: Path, binary: str) -> str:
    """An executable that loads one account's key file, selects its data home, and runs the primary binary."""
    return (
        "#!/bin/sh\n"
        "set -a\n"
        f". {_sh_double_quoted(str(key_file))}\n"
        "set +a\n"
        f"export XDG_DATA_HOME={_sh_double_quoted(str(data_home))}\n"
        'export OPENCODE_API_KEY="$OPENCODE_GO_API_KEY"\n'
        f'exec {_sh_double_quoted(binary)} "$@"\n'
    )


def _write_extra_opencode(settings: dict[str, Any], plan: dict[str, Any], env: dict[str, str], home: Path) -> None:
    """One OpenCode instance per extra account: 0600 auth.json, a 0600 key file, and a keyless wrapper."""
    rows = _account_rows(plan, "opencode")
    keys = _opencode_account_keys(env) if rows else {}
    entry = (plan.get("providers") or {}).get("opencode") or {}
    binary = str(entry.get("binary") or home / ".opencode" / "bin" / "opencode")
    for row in rows:
        instance_id = row["instance_id"]
        data_home = home / ".local" / "share" / "opencode-accounts" / instance_id
        key = keys.get(instance_id)
        _write_opencode_auth(data_home, key)
        key_file = home / _safe_relative(f".config/opencode/accounts/{instance_id}.env")
        wrapper = home / _safe_relative(f".config/opencode/accounts/{instance_id}.sh")
        if key is None:
            key_file.unlink(missing_ok=True)
            wrapper.unlink(missing_ok=True)
            continue
        quoted = key.replace("'", "'\\''")
        _secure_write(key_file, f"OPENCODE_GO_API_KEY='{quoted}'\n")
        _secure_write(wrapper, _account_wrapper(key_file, data_home, binary), mode=0o755)
        _put_instance(settings, instance_id, {
            "driver": "opencode",
            "enabled": True,
            "displayName": str(row.get("display_name") or instance_id),
            "binaryPath": str(wrapper),
            "environment": [{"name": "XDG_DATA_HOME", "value": str(data_home)}],
        })


def _write_files(plan: dict[str, Any], home: Path) -> None:
    files = plan.get("files") or {}
    if not isinstance(files, dict):
        raise ValueError("Provider Plan files must be a mapping")
    for name, encoded in files.items():
        relative = _safe_relative(str(name))
        try:
            text = base64.b64decode(str(encoded), validate=True).decode("utf-8")
        except Exception as exc:  # noqa: BLE001 - a malformed plan is a launch error
            raise ValueError(f"Provider Plan file {name!r} is not base64 text") from exc
        _secure_write(home / relative, text, mode=0o644)


def _apply_defaults(settings: dict[str, Any], plan: dict[str, Any]) -> None:
    defaults = plan.get("t3_defaults")
    if not isinstance(defaults, dict) and plan.get("t3_defaults_path"):
        defaults = _read_json(Path(str(plan["t3_defaults_path"])), {})
    if not isinstance(defaults, dict):
        return
    defaults = dict(defaults)
    entry = defaults.pop("writingModelEntry", None)
    for key, value in defaults.items():
        if not settings.get(key):
            settings[key] = value
    if entry:
        try:
            try:
                from shared import writing_model
            except ImportError:  # installed beside this script in the image
                import writing_model
            writing_model.apply(settings, entry, os.environ)
        except Exception:  # noqa: BLE001 - a missing Writing Model must not stop the sandbox
            pass


def apply_plan(plan: dict[str, Any], *, env: dict[str, str] | None = None, home: Path | None = None) -> dict[str, Any]:
    """Apply one Provider Plan and return the settings written to ``t3_base``."""
    values = dict(os.environ if env is None else env)
    base = Path(str(plan.get("home") or home or values.get("HOME") or "/root")).expanduser()
    t3_base = Path(str(plan.get("t3_base") or values.get("T3_BASE_DIR") or base / ".t3")).expanduser()
    settings_path = t3_base / "userdata" / "settings.json"
    settings = _read_json(settings_path, {})
    if not isinstance(settings, dict):
        settings = {}
    instances = settings.get("providerInstances")
    if not isinstance(instances, dict):
        settings["providerInstances"] = {}
    _normalize_instance_environments(settings)
    _write_antigravity(plan, settings, values, base, t3_base)
    _write_opencode(plan, settings, values, base)
    _write_existing_runtime(settings, plan, values, base)
    written_extra = _write_extra_runtimes(settings, plan, values)
    _disable_unlisted_runtime_accounts(settings, written_extra)
    _write_extra_opencode(settings, plan, values, base)
    _apply_defaults(settings, plan)
    _filter_disabled_runtime_favorites(settings)
    _write_files(plan, base)
    _secure_write(settings_path, _json(settings), mode=0o644)
    return settings


def _plan_from_args(args: argparse.Namespace) -> dict[str, Any]:
    if args.plan:
        return json.loads(Path(args.plan).read_text(encoding="utf-8"))
    encoded = os.environ.get("FACTORY_PROVIDER_PLAN_B64", "").strip()
    if encoded:
        return json.loads(base64.b64decode(encoded))
    return {}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, default=None, help="Plan JSON file. Defaults to FACTORY_PROVIDER_PLAN_B64.")
    parser.add_argument("--home", type=Path, default=None, help="Sandbox home. Defaults to HOME.")
    args = parser.parse_args(argv)
    try:
        plan = _plan_from_args(args)
        if args.home is not None:
            plan["home"] = str(args.home)
        apply_plan(plan)
    except Exception as exc:  # noqa: BLE001 - startup reports the reason and exits
        print(f"factory: provider setup failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
