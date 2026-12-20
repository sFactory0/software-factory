"""Controller-owned checkpoints, outside all mounts writable by an agent."""

import json
from pathlib import Path
import re
import shutil
import uuid

from sandbox.automations._bundle import bundle_script  # noqa: F401 - runtime seam re-export


def get_attr_or_key(value, name, default=None):
    return (
        value.get(name, default)
        if isinstance(value, dict)
        else getattr(value, name, default)
    )


def verification_tail(result, limit=400) -> str:
    """Return a single-line redacted tail of stage stdout/stderr for run logs."""
    chunks = [getattr(result, "stderr", "") or "", getattr(result, "stdout", "") or ""]
    combined = "\n".join(part for part in chunks if part).strip()
    if not combined:
        return ""
    safe = re.sub(
        r"(?i)(authorization\s*[:=]\s*(?:bearer\s+)?|access_token[=:]\s*|refresh_token[=:]\s*|password[=:]\s*)[^\s,;]+",
        r"\1[REDACTED]",
        combined[-limit:],
    )
    return " ".join(safe.splitlines())


def stage_task_inputs(task, container, eligible_issues=None):
    """Write validated task supporting files and eligible issues into controller-owned inputs."""
    root = container.state / "task-inputs"
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    for name, content in task.files.items():
        target = (root / name).resolve()
        if not target.is_relative_to(root.resolve()):
            raise ValueError("Unsafe task supporting file")
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        target.write_text(content, encoding="utf-8")
        target.chmod(0o600)
    if eligible_issues is not None:
        issues_path = root / "eligible-issues.json"
        issues_path.write_text(
            json.dumps(eligible_issues, ensure_ascii=False), encoding="utf-8"
        )
        issues_path.chmod(0o600)


def build_prompt(
    task, attempts, delegation_target=None, *, repository_checks=False
) -> str:
    """Format the authorized task goal, invoked skill, attempt progress, and JSON contract."""
    context = "\n".join(
        f"Attempt {x['index']}: {x['status']} ({x.get('failure_class') or 'no structured failure'})."
        for x in attempts
    )
    continuation = (
        "Continue the existing checkout and preserve useful edits from earlier attempts."
        if attempts
        else "Start from the checked out task branch."
    )
    skill_text = (getattr(task, "skill", "") or "").strip()
    skill_block = f"Invoked skill:\n{skill_text}\n\n" if skill_text else ""
    delegation = ""
    if delegation_target is not None:
        target = json.dumps(delegation_target, separators=(",", ":"))
        delegation = (
            "Run-selected Subagent Model: every delegated T3 child, including discovery, "
            f"review, and verification, must pass `target` exactly {target}. Do not use "
            "provider-native subagents. Do not substitute another model or a fallback. "
            "If this target is unavailable, report needs_decision.\n\n"
        )
    return (
        "You are implementing an authorized Software Factory automation task.\n"
        f"{skill_block}"
        f"Original task goal:\n{task.prompt}\n\n{continuation}\n"
        f"Prior attempt progress:\n{context or 'No prior attempts.'}\n\n"
        "Read applicable AGENTS.md and task supporting instructions in /state/task-inputs. "
        "Stay within this repository and task scope. Do not create a PR, merge, deploy, or ask an external system to publish. "
        "Commit your completed work in the checkout before finishing; only committed changes are bundled and published, "
        "untracked files are never included, and do not commit credentials or local environment files. "
        f"{delegation}"
        "Before delegating, publish a plan as a fenced JSON block with this shape: "
        '{"subtasks":[{"id":"...","title":"...","phase":"discover|implement|verify","depends_on":[],"role":"..."}]} '
        "Then use delegate_task for each subtask and keep the title identical so the dashboard can map the subagent thread. "
        "You may decide implement, no_change, or needs_decision. "
        + (
            ""
            if repository_checks
            else "If implementing, include nonempty verification_commands as argv arrays. "
        )
        + 'End with a JSON object: {"decision":"implement|no_change|needs_decision",'
        '"summary":"..."'
        + ("" if repository_checks else ',"verification_commands":[["command","arg"]]')
        + "}"
    )


def request_id(run_id, index, kind):
    return str(uuid.uuid5(uuid.UUID(hex=run_id), f"attempt:{index}:{kind}"))


def load_meta(container):
    path = container.directory / "executor.json"
    if path.is_symlink():
        raise ValueError("Unsafe controller checkpoint")
    if not path.is_file():
        return {}
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("Invalid controller checkpoint")
    return value


def save_meta(container, changes):
    current = load_meta(container)
    current.update(changes)
    path = container.directory / "executor.json"
    temporary = path.with_suffix(".tmp")
    if temporary.is_symlink():
        raise ValueError("Unsafe checkpoint temporary file")
    temporary.write_text(json.dumps(current, separators=(",", ":")), encoding="utf-8")
    temporary.chmod(0o600)
    temporary.replace(path)


def copy_resume(root, run, container):
    if not run.resume_of:
        return
    source = Path(root) / "automations" / "runs" / run.resume_of
    workspace = source / "workspace"
    if source.is_symlink() or workspace.is_symlink() or not workspace.is_dir():
        raise ValueError("Saved workspace is unavailable")
    if not any(container.workspace.iterdir()):
        shutil.copytree(
            workspace, container.workspace, dirs_exist_ok=True, symlinks=True
        )
    checkpoint = source / "executor.json"
    if checkpoint.is_symlink() or not checkpoint.is_file():
        raise ValueError("Saved controller checkpoint is unavailable")
    previous = json.loads(checkpoint.read_text(encoding="utf-8"))
    # A resume receives fresh credentials and a new T3 thread. Only portable work survives.
    save_meta(
        container,
        {
            "base_commit": previous.get("base_commit"),
            "attempts": previous.get("attempts", []),
            "attempt_start": 0,
        },
    )


def final_response(projection, run_id):
    decoder = json.JSONDecoder()
    for item in reversed(projection.get("turnItems", [])):
        if item.get("runId") != run_id or item.get("type") != "assistant_message":
            continue
        text = item.get("text", "")
        if not isinstance(text, str):
            continue
        for index, char in enumerate(text):
            if char != "{":
                continue
            try:
                value, _ = decoder.raw_decode(text[index:])
            except ValueError:
                continue
            if isinstance(value, dict) and value.get("decision") in {
                "implement",
                "no_change",
                "needs_decision",
            }:
                return value
    return {}
