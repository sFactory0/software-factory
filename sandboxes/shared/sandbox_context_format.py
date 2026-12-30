"""Human-readable presentation for the sandbox context report (ADR 0190)."""

from __future__ import annotations

from typing import Any


def _row(label: str, value: Any) -> str:
    return f"  {label + ':':<20} {value if value not in (None, '') else 'unknown'}"


def _presence(value: Any) -> str:
    return "present" if value is True else "absent" if value is False else "unknown"


def _mapping(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _amount(value: Any, unit: str) -> str:
    """A launch resource with its unit; a value the Workstation Context could not report is unknown."""
    numeric = isinstance(value, (int, float)) and not isinstance(value, bool)
    return f"{value} {unit}" if numeric else "unknown"


def _resource_rows(workstation: dict[str, Any]) -> list[str]:
    """The launch-time CPU and memory the Workstation Context reports; a context without them shows unknown."""
    resources = _mapping(workstation.get("resources"))
    cpu, memory = _mapping(resources.get("cpu")), _mapping(resources.get("memory"))
    rows = [_row("Size", resources["size"])] if resources.get("size") else []
    rows.append(_row("CPU", f"request {_amount(cpu.get('request'), 'CPU')}, limit {_amount(cpu.get('limit'), 'CPU')}"))
    rows.append(_row("Memory", f"request {_amount(memory.get('request_mib'), 'MiB')}, limit {_amount(memory.get('limit_mib'), 'MiB')}"))
    rows.append(_row("Burst", resources.get("burst")))
    return rows


def format_context(data: dict[str, Any]) -> str:
    sandbox, launch, preview = data["sandbox"], data["launch"], data["preview"]
    repo, python, persistence, workstation = data["repository"], data["python"], data["persistence"], data["workstation"]
    lines = ["Software Factory context (read-only; no dependencies installed, no external calls)", "", "Workstation"]
    lines.extend([
        _row("Kind", workstation.get("label") or workstation.get("kind")),
        _row("Backend", " / ".join(value for value in (workstation.get("backend"), workstation.get("isolation")) if value)),
        _row("Capabilities", ", ".join(workstation.get("capabilities") or [])),
        _row("Access", ", ".join(f"{name}={value}" for name, value in sorted((workstation.get("access") or {}).items()))),
        *_resource_rows(workstation),
        _row("Source", workstation.get("source")),
    ])
    lines.extend(["", "Sandbox"])
    lines.extend([
        _row("Name", sandbox["name"]),
        _row("Sandbox ID", sandbox["sandbox_id"]),
        _row("App", sandbox["app"]),
        _row("Profile / region", " / ".join(value for value in (sandbox["profile"], sandbox["region"]) if value)),
        _row("Image", sandbox["image"]),
    ])
    lines.extend(["", "Launch"])
    flags = ", ".join(f"{name}={value}" for name, value in launch["flags"].items()) or "none recorded"
    lines.append(_row("Flags", flags))
    lines.append(_row("Ports", ", ".join(f"{name}={value}" for name, value in launch["ports"].items()) or "none recorded"))
    lines.append(_row("Snapshot resume", "yes" if launch["resumed_snapshot"] else "no"))
    lines.extend(["", "Preview"])
    lines.append(_row("URL", preview["url"]))
    lines.append(_row("Listening", "yes" if preview["listening"] else "no" if preview["listening"] is not None else "unknown"))
    lines.extend(["", "Repository"])
    lines.extend([
        _row("Working directory", repo["working_directory"]),
        _row("Repository", repo.get("identity")),
        _row("Worktree", repo["worktree"]),
        _row("Linked worktree", "yes" if repo["linked"] else "no" if repo["inside"] else "unknown"),
        _row("Main checkout", repo["target_dir"] or repo["main_checkout"]),
        _row("Branch", repo["branch"]),
        _row("Commit", repo["commit_short"]),
        _row("Launch commit", repo.get("launch_commit")),
        _row("Dirty", "yes" if repo["dirty"] else "no" if repo["inside"] else "unknown"),
        _row("Launch record", repo["version_file"] if repo["version_recorded"] else "missing"),
    ])
    lines.extend(["", "Python"])
    lines.extend([
        _row("Selected", python["selected"]),
        _row("Version", python["selected_version"]),
        _row("Selection", python["selected_source"]),
        _row("VIRTUAL_ENV", python["virtual_env"]),
        _row("Worktree venv", python["worktree_venv"]),
        _row("Sandbox venv", python["sandbox_python"]),
        _row("Resolver", f"{python['resolver_dir']} (PATH position {python['resolver_path_position']})" if python["resolver_on_path"] else python["resolver_dir"]),
        _row("Modal CLI", f"{python['modal']} ({python['modal_version']})" if python["modal"] else "not installed"),
    ])
    lines.extend(["", "Credentials (names and sources only)"])
    for item in data["credentials"]["items"]:
        source = "" if item["source"] == "unset" else f"  ({item['source']})"
        lines.append(f"  {item['name']:<28} {item['state']}{source}")
    lines.extend(["", "Persistence"])
    lines.extend([
        _row("T3 usage", persistence["t3_usage"]),
        _row("T3 storage", f"{persistence['t3_storage']['path']} ({_presence(persistence['t3_storage']['present'])})"),
        _row("Snapshot resumed", "yes" if persistence["snapshot_resumed"] else "no"),
    ])
    for boundary in persistence["boundaries"]:
        lines.append(f"  - {boundary}")
    if data["unknowns"]:
        lines.extend(["", "Unknowns"])
        lines.extend(f"  - {item}" for item in data["unknowns"])
    return "\n".join(lines)


def format_python(data: dict[str, Any]) -> str:
    python = data["python"]
    lines = [
        "=== Python Environment ===",
        f"Working directory:   {python['working_directory']}",
        f"Worktree venv:       {python['worktree_venv'] or 'not present (nothing was created)'}",
        f"Selected interpreter: {python['selected'] or 'not found'}",
        f"Version:             {python['selected_version'] or 'unknown'}",
        f"Selection:           {python['selected_source'] or 'unknown'}",
        f"VIRTUAL_ENV:         {python['virtual_env'] or 'unset'}",
        f"Sandbox venv:        {python['sandbox_python'] or 'not present'}",
        f"Resolver:            {python['resolver_dir'] or 'not installed'}"
        + (f" (PATH position {python['resolver_path_position']})" if python["resolver_on_path"] else ""),
        f"Modal CLI:           {python['modal'] or 'not installed'}"
        + (f" ({python['modal_version']})" if python["modal_version"] else ""),
    ]
    return "\n".join(lines)
