#!/usr/bin/python3
"""Read-only orientation for a Development Sandbox: where am I, which code and Python run here?

Installed as ``check-software-factory`` and linked as ``check-sf`` (ADR 0190). Plain
``check-sf`` keeps the original provenance summary; ``--context`` prints the full
report, ``--json`` prints it as JSON, and ``--python`` is what ``check-modal``
delegates to.

The report is deliberately local and dependency-free: it imports only the standard
library, never runs ``repo-bootstrap``, never creates a virtualenv, and makes no
network calls beyond a loopback connection that asks whether the preview port is
listening. Values from the environment are shown by name and state only; a secret is
never included.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
from typing import Any

try:  # imported as shared.sandbox_context in the repository
    from .sandbox_context_format import format_context, format_python
    from .sandbox_context_repo import launch_commit, repository_identity
except ImportError:  # installed as a script beside sandbox_context_format.py
    from sandbox_context_format import format_context, format_python
    from sandbox_context_repo import launch_commit, repository_identity

SCHEMA = 1
DEFAULT_VERSION_FILE = Path("/etc/software-factory-version.json")
WORKSPACE_MARKER = Path("/root/.workspace-target-dir")
T3_STORAGE = Path("/root/.t3-storage")
RESOLVER_DIR = Path("/opt/sf-worktree-bin")
FACTORY_REPOSITORY = "software-factory"
DEFAULT_PORT = 3000

LAUNCH_VARIABLES = (
    "ENABLE_T3",
    "ENABLE_T3_PERSISTENCE",
    "ENABLE_BROWSER",
    "ENABLE_MODAL",
    "ENABLE_SOPS",
    "ENABLE_REACT_NATIVE",
    "ENABLE_XFCE",
    "ENABLE_DOCKER",
    "ENABLE_CLOUDFLARE",
    "FULL_CLONE",
    "NO_REPO",
)
PORT_VARIABLES = ("PORT", "T3_PORT", "METRO_PORT", "XFCE_PORT")
CREDENTIAL_NAMES = (
    "GH_TOKEN",
    "GH_ORG_NAME",
    "RESOURCE_PLANE_ADMIN_TOKEN",
    "RESOURCE_PLANE_DOMAIN",
    "AGE_PRIVATE_KEY",
    "CLOUDFLARE_TUNNEL_TOKEN",
    "OPENCODE_GO_API_KEY",
    "FACTORY_OPENCODE_ACCOUNTS",
)
PERSISTENCE_BOUNDARIES = (
    "T3 Usage Persistence keeps usage records only; it does not keep worktrees, checkouts, or uncommitted changes.",
    "A worktree and its .venv live in this sandbox's filesystem; they survive only while the sandbox runs or through a Filesystem Snapshot.",
)


def _env(env: dict[str, str], name: str, default: str = "") -> str:
    value = env.get(name, default)
    return value.strip() if isinstance(value, str) else default


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _run(argv: list[str], *, cwd: Path | None = None, env: dict[str, str] | None = None) -> str | None:
    try:
        result = subprocess.run(
            argv,
            cwd=str(cwd) if cwd is not None else None,
            env=env,
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout.strip() if result.returncode == 0 else None


def _git(root: Path, *args: str, env: dict[str, str] | None = None) -> str | None:
    return _run(["git", "-C", str(root), *args], env=env)


def _git_report(cwd: Path, env: dict[str, str]) -> dict[str, Any]:
    inside = _git(cwd, "rev-parse", "--is-inside-work-tree", env=env) == "true"
    if not inside:
        return {"inside": False, "identity": None, "worktree": None, "branch": None, "commit": None, "commit_short": None, "dirty": None, "linked": False, "main_checkout": None, "worktrees": []}
    top = Path(_git(cwd, "rev-parse", "--show-toplevel", env=env) or cwd)
    remote_url = _git(top, "remote", "get-url", "origin", env=env)
    if not remote_url:
        names = (_git(top, "remote", env=env) or "").splitlines()
        remote_url = _git(top, "remote", "get-url", names[0].strip(), env=env) if names else None
    git_dir_text = _git(top, "rev-parse", "--absolute-git-dir", env=env)
    common_text = _git(top, "rev-parse", "--git-common-dir", env=env)
    git_dir = Path(git_dir_text) if git_dir_text else None
    common = Path(common_text) if common_text else None
    if common is not None and not common.is_absolute():
        common = (top / common).resolve()
    linked = bool(git_dir and common and git_dir.resolve() != common.resolve())
    branch = _git(top, "symbolic-ref", "--short", "HEAD", env=env) or _git(top, "rev-parse", "--abbrev-ref", "HEAD", env=env)
    commit = _git(top, "rev-parse", "HEAD", env=env)
    short = _git(top, "rev-parse", "--short", "HEAD", env=env)
    status = _git(top, "status", "--porcelain", env=env)
    worktrees: list[str] = []
    listing = _git(top, "worktree", "list", "--porcelain", env=env) or ""
    for line in listing.splitlines():
        if line.startswith("worktree "):
            worktrees.append(line.removeprefix("worktree ").strip())
    return {
        "inside": True,
        "identity": repository_identity(remote_url),
        "worktree": str(top),
        "branch": branch,
        "commit": commit,
        "commit_short": short,
        "dirty": bool(status),
        "linked": linked,
        "main_checkout": worktrees[0] if worktrees else (str(top) if not linked else None),
        "worktrees": worktrees,
    }


def _target_dir(version: dict[str, Any], git: dict[str, Any]) -> str | None:
    candidates = [version.get("target_dir"), _workspace_marker(), git.get("main_checkout")]
    for candidate in candidates:
        if isinstance(candidate, str) and candidate and _is_dir(Path(candidate)):
            return str(Path(candidate).resolve())
    return None


def _is_dir(path: Path) -> bool:
    try:
        return path.is_dir()
    except OSError:
        return False


def _workspace_marker() -> str | None:
    try:
        return WORKSPACE_MARKER.read_text(encoding="utf-8").strip() or None
    except OSError:
        return None


def _path_without_resolver(env: dict[str, str]) -> str:
    entries = []
    for entry in env.get("PATH", "").split(os.pathsep):
        if not entry:
            continue
        try:
            if Path(entry).resolve() == RESOLVER_DIR.resolve():
                continue
        except OSError:
            if entry == str(RESOLVER_DIR):
                continue
        entries.append(entry)
    return os.pathsep.join(entries)


def _which(name: str, env: dict[str, str]) -> str | None:
    return shutil.which(name, path=_path_without_resolver(env))


def _version_text(path: str | Path) -> str | None:
    output = _run([str(path), "--version"])
    return output.splitlines()[0].strip() if output else None


def _nearest_venv(cwd: Path) -> tuple[Path | None, Path | None]:
    """The nearest `.venv/bin/python`, stopping at the repository boundary; nothing is created."""
    for directory in (cwd.resolve(), *cwd.resolve().parents):
        candidate = directory / ".venv" / "bin" / "python"
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return directory, candidate
        if (directory / ".git").exists():
            return None, None
    return None, None


def _python_report(cwd: Path, env: dict[str, str], target_dir: str | None) -> dict[str, Any]:
    venv_root, venv_python = _nearest_venv(cwd)
    fallback = _which("python3", env)
    selected = str(venv_python) if venv_python is not None else fallback
    resolver_entries = [index for index, entry in enumerate(env.get("PATH", "").split(os.pathsep)) if entry and Path(entry).resolve() == RESOLVER_DIR.resolve()]
    modal = None
    if selected:
        same_dir = Path(selected).with_name("modal")
        modal = str(same_dir) if same_dir.is_file() and os.access(same_dir, os.X_OK) else _which("modal", env)
    sandbox_python = None
    if target_dir:
        candidate = Path(target_dir) / ".venv" / "bin" / "python3"
        sandbox_python = str(candidate) if candidate.is_file() else None
    return {
        "working_directory": str(cwd),
        "worktree_root": str(venv_root) if venv_root is not None else None,
        "worktree_venv": str(venv_root / ".venv") if venv_root is not None else None,
        "worktree_python": str(venv_python) if venv_python is not None else None,
        "selected": selected,
        "selected_version": _version_text(selected) if selected else None,
        "selected_source": "nearest Worktree Virtualenv" if venv_python is not None else ("Sandbox Virtualenv / PATH fallback" if fallback else None),
        "virtual_env": env.get("VIRTUAL_ENV") or None,
        "sandbox_python": sandbox_python,
        "resolver_dir": str(RESOLVER_DIR) if RESOLVER_DIR.is_dir() else None,
        "resolver_on_path": bool(resolver_entries),
        "resolver_path_position": resolver_entries[0] if resolver_entries else None,
        "modal": modal,
        "modal_version": _version_text(modal) if modal else None,
        "created_by_check": False,
    }


def _listening(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.2):
            return True
    except OSError:
        return False


def _preview_report(env: dict[str, str]) -> dict[str, Any]:
    raw = _env(env, "PORT", str(DEFAULT_PORT))
    try:
        port = int(raw)
    except ValueError:
        return {"port": raw, "hostname": env.get("HOSTNAME") or None, "url": None, "listening": None, "unknown": "PORT is not a number"}
    return {
        "port": port,
        "hostname": env.get("HOSTNAME") or None,
        "url": f"http://localhost:{port}",
        "listening": _listening(port),
        "unknown": None,
    }


def _credential_sources(env: dict[str, str]) -> dict[str, str]:
    raw = _env(env, "FACTORY_CREDENTIAL_SOURCES")
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except ValueError:
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(name): str(source) for name, source in data.items() if isinstance(source, str)}


def _credentials_report(env: dict[str, str]) -> dict[str, Any]:
    sources = _credential_sources(env)
    rows = []
    for name in CREDENTIAL_NAMES:
        present = bool(_env(env, name))
        rows.append({
            "name": name,
            "state": "set" if present else "unset",
            "source": (sources.get(name) or "process environment") if present else "unset",
        })
    return {"known_sources": bool(sources), "items": rows}


def _resource_number(raw: str) -> int | float | str:
    """A launch resource the environment names as a number; an absent or unreadable value is unknown."""
    for convert in (int, float):
        try:
            return convert(raw)
        except ValueError:
            continue
    return "unknown"


def _resources_from_env(env: dict[str, str]) -> dict[str, Any]:
    """The launch-time CPU and memory of the environment, in the shape of the Workstation Context document (ADR 0189)."""
    resources: dict[str, Any] = {
        "cpu": {"request": _resource_number(_env(env, "WORKSTATION_CPU_REQUEST")), "limit": _resource_number(_env(env, "WORKSTATION_CPU_LIMIT"))},
        "memory": {
            "request_mib": _resource_number(_env(env, "WORKSTATION_MEMORY_REQUEST_MIB")),
            "limit_mib": _resource_number(_env(env, "WORKSTATION_MEMORY_LIMIT_MIB")),
        },
        "burst": _env(env, "WORKSTATION_BURST") or "unknown",
    }
    size = _env(env, "WORKSTATION_SIZE")
    return {"size": size, **resources} if size else resources


def _workstation_report(env: dict[str, str]) -> dict[str, Any]:
    """Reuse the Workstation Context (ADR 0189) instead of re-deriving where this session runs."""
    path = Path(_env(env, "WORKSTATION_CONTEXT_FILE") or "/etc/factory/workstation.json")
    document = _read_json(path)
    if document is None:
        path = Path(_env(env, "HOME") or Path.home()) / ".config/software-factory/workstation.json"
        document = _read_json(path)
    if document is not None:
        return {"source": str(path), **document}
    kind = _env(env, "WORKSTATION_KIND") or None
    return {
        "source": "environment" if kind else None,
        "kind": kind,
        "label": _env(env, "WORKSTATION_LABEL") or None,
        "backend": _env(env, "WORKSTATION_BACKEND") or None,
        "isolation": _env(env, "WORKSTATION_ISOLATION") or None,
        "capabilities": [item for item in _env(env, "WORKSTATION_CAPABILITIES").split(",") if item],
        "access": {},
        "resources": _resources_from_env(env),
        "unknown": [item for item in _env(env, "WORKSTATION_UNKNOWN").split(",") if item] or (["workstation context"] if not kind else []),
    }


def _t3_storage_state() -> dict[str, Any]:
    """Describe the T3 usage volume; a non-root sandbox may be unable to inspect /root instead of failing."""
    try:
        present = T3_STORAGE.exists()
    except OSError:
        return {"path": str(T3_STORAGE), "present": None, "mounted": None}
    try:
        mounted = os.path.ismount(T3_STORAGE) if present else False
    except OSError:
        mounted = None
    return {"path": str(T3_STORAGE), "present": present, "mounted": mounted}


def _persistence_report(env: dict[str, str], version: dict[str, Any], target_dir: str | None) -> dict[str, Any]:
    raw = _env(env, "ENABLE_T3_PERSISTENCE")
    if raw == "0":
        usage = "disabled"
    elif raw == "1":
        usage = "enabled"
    else:
        usage = "not set (startup default)"
    lineage = {
        key: version[key]
        for key in ("origin_commit", "resumed_commit", "resumed_commit_short", "resumed_at", "launched_at")
        if version.get(key)
    }
    return {
        "t3_usage": usage,
        "t3_storage": _t3_storage_state(),
        "snapshot_resumed": _env(env, "RESUME_SNAPSHOT") == "1" or bool(version.get("resumed_at")),
        "lineage": lineage,
        "target_dir": target_dir,
        "boundaries": list(PERSISTENCE_BOUNDARIES),
    }


def gather(
    *,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    version_file: Path | None = None,
) -> dict[str, Any]:
    """The report as plain data. Every read is local; secrets are listed by name only."""
    working = Path(cwd) if cwd is not None else Path.cwd()
    environment = dict(os.environ) if env is None else dict(env)
    version_path = Path(version_file) if version_file is not None else DEFAULT_VERSION_FILE
    version = _read_json(version_path) or {}
    git = _git_report(working, environment)
    target_dir = _target_dir(version, git)
    python = _python_report(working, environment, target_dir)
    preview = _preview_report(environment)
    credentials = _credentials_report(environment)
    workstation = _workstation_report(environment)
    runtime = workstation.get("label") or ("VM Sandbox" if _env(environment, "ENABLE_DOCKER") == "1" else ("Standard Sandbox" if _env(environment, "IS_SANDBOX") == "1" else None))
    unknowns: list[str] = []
    if not version:
        unknowns.append("The launch record is missing, so the launch commit and recorded target directory are unknown.")
    elif not version.get("target_dir"):
        unknowns.append("The launch record has no target_dir; a snapshot resume cannot use it as a fallback.")
    if not git["inside"]:
        unknowns.append("The working directory is not inside a Git worktree, so the current revision is unknown.")
    if not target_dir:
        unknowns.append("The main checkout could not be identified.")
    if not python["selected"]:
        unknowns.append("No Python interpreter was found on PATH.")
    if not credentials["known_sources"]:
        unknowns.append("Credential source metadata is absent; set/unset is known, but the owning surface is not.")
    if runtime is None:
        unknowns.append("The sandbox runtime could not be determined from the environment.")
    if not workstation.get("kind") or workstation.get("kind") == "unknown":
        unknowns.append("The Workstation Context is unavailable; the workstation kind, isolation, and access are unknown.")
    return {
        "schema": SCHEMA,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "workstation": workstation,
        "sandbox": {
            "name": _env(environment, "SANDBOX_NAME") or None,
            "app": _env(environment, "MODAL_APP_NAME") or None,
            "sandbox_id": _env(environment, "MODAL_SANDBOX_ID") or None,
            "task_id": _env(environment, "MODAL_TASK_ID") or None,
            "profile": _env(environment, "MODAL_PROFILE") or None,
            "region": _env(environment, "MODAL_REGION") or None,
            "image": _env(environment, "MODAL_IMAGE_ID") or None,
            "runtime": runtime,
        },
        "launch": {
            "flags": {name: environment[name] for name in LAUNCH_VARIABLES if name in environment},
            "ports": {name: environment[name] for name in PORT_VARIABLES if environment.get(name)},
            "resumed_snapshot": _env(environment, "RESUME_SNAPSHOT") == "1",
        },
        "preview": preview,
        "repository": {
            "working_directory": str(working),
            "target_dir": target_dir,
            "version_file": str(version_path),
            "version_recorded": bool(version),
            "version": version,
            "launch_commit": launch_commit(version),
            **git,
        },
        "python": python,
        "credentials": credentials,
        "persistence": _persistence_report(environment, version, target_dir),
        "unknowns": unknowns,
    }


def format_provenance(version_file: Path, env: dict[str, str]) -> str:
    version = _read_json(version_file)
    lines = ["=== Software-Factory Provenance ==="]
    if version:
        lines.extend(json.dumps(version, indent=2).splitlines())
    else:
        lines.extend([
            f"Commit:       {_env(env, 'SOFTWARE_FACTORY_COMMIT') or 'unknown'}",
            f"Short SHA:    {_env(env, 'SOFTWARE_FACTORY_COMMIT_SHORT') or 'unknown'}",
            f"Ref:          {_env(env, 'SOFTWARE_FACTORY_REF') or 'unknown'}",
            f"Dirty State:  {_env(env, 'SOFTWARE_FACTORY_DIRTY') or '0'}",
        ])
    commit = str((version or {}).get("resumed_commit") or (version or {}).get("commit") or _env(env, "SOFTWARE_FACTORY_COMMIT"))
    org = _env(env, "GH_ORG_NAME")
    lines.extend(["", "=== GitHub Comparison URL ==="])
    if not org:
        lines.append("Comparison URL unavailable (GH_ORG_NAME is not set).")
    elif commit and commit != "unknown":
        lines.append("Diff against main:")
        lines.append(f"https://github.com/{org}/{FACTORY_REPOSITORY}/compare/{commit}...main")
    else:
        lines.append("Commit SHA unknown; comparison URL unavailable.")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="check-sf",
        description="Read-only Software Factory provenance and sandbox context.",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--context", action="store_true", help="Show the full sandbox, repository, Python, preview, credential, and persistence report.")
    mode.add_argument("--python", action="store_true", help="Show only the selected Python environment (check-modal uses this).")
    parser.add_argument("--json", action="store_true", dest="as_json", help="Print the context report as JSON.")
    parser.add_argument("--version-file", type=Path, default=DEFAULT_VERSION_FILE, metavar="PATH", help="Read provenance from PATH instead of the launch record.")
    args = parser.parse_args(argv)
    environment = dict(os.environ)
    if not args.context and not args.python and not args.as_json:
        print(format_provenance(args.version_file, environment))
        return 0
    data = gather(env=environment, version_file=args.version_file)
    if args.python:
        if args.as_json:
            print(json.dumps({"schema": SCHEMA, "python": data["python"]}, indent=2))
        else:
            print(format_python(data))
        return 0
    if args.as_json:
        print(json.dumps(data, indent=2, sort_keys=True))
    else:
        print(format_context(data))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
