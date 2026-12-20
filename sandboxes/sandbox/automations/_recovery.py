"""Honest artifact-survival checks for Resume and explicit Restart.

Host execution keeps its run directory under the Factory Host state directory. Future
sandbox execution plugs into the same verification seam: identity/profile through
``sandbox_checker`` and the same checkout/thread rules for the located workspace.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import subprocess
from typing import Callable

from ._bundle import InvalidBundleError, host_artifact_base, host_artifact_reference

RUN_ID_RE = re.compile(r"[A-Za-z0-9_-]{1,128}\Z")
COMMIT_RE = re.compile(r"[0-9a-f]{40,64}\Z")
_GIT_RE = re.compile(r"[0-9a-f]{40,64}\Z")


@dataclass(frozen=True)
class RecoveryInspection:
    """What a Resume request may truthfully claim about the preserved artifacts."""

    resumable: bool
    checkout_survived: bool
    conversation_survived: bool
    artifact_path: str | None = None
    artifact_head: str | None = None
    reasons: tuple[str, ...] = ()

    @property
    def detail(self) -> str:
        return "; ".join(self.reasons)


def run_directory(root_dir, run_id: str) -> Path:
    if not isinstance(run_id, str) or not RUN_ID_RE.fullmatch(run_id):
        raise ValueError("Invalid automation run identity")
    return Path(root_dir) / "automations" / "runs" / run_id


def _nonempty_directory(path: Path) -> bool:
    try:
        if path.is_symlink() or not path.is_dir():
            return False
        return any(path.iterdir())
    except OSError:
        return False


def _git(workspace: Path, *args: str) -> str | None:
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": os.environ.get("HOME", "/tmp"),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_TRACE": "0",
    }
    try:
        result = subprocess.run(
            ["git", "-C", str(workspace), *args],
            capture_output=True,
            text=True,
            timeout=20,
            env=env,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode:
        return None
    return (result.stdout or "").strip()


def _meta(run_dir: Path) -> dict:
    path = run_dir / "executor.json"
    if path.is_symlink() or not path.is_file():
        return {}
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return {}
    return value if isinstance(value, dict) else {}


def recorded_base(root_dir, run_id: str) -> str | None:
    try:
        value = _meta(run_directory(root_dir, run_id)).get("base_commit")
    except ValueError:
        return None
    return value if isinstance(value, str) and COMMIT_RE.fullmatch(value) else None


def valid_checkout(workspace: Path, base_commit: str | None = None) -> tuple[bool, str | None]:
    """Check the isolated git worktree and its recorded base lineage."""
    if not _nonempty_directory(workspace):
        return False, "Automation checkout is unavailable"
    head = _git(workspace, "rev-parse", "--verify", "HEAD^{commit}")
    if not head or not _GIT_RE.fullmatch(head):
        return False, "Automation checkout has no verifiable git HEAD"
    if base_commit:
        if not COMMIT_RE.fullmatch(base_commit):
            return False, "Run has an invalid recorded base commit"
        if base_commit != head and _git(
            workspace, "merge-base", "--is-ancestor", base_commit, head
        ) is None:
            return False, "Automation checkout does not match its recorded base commit"
    return True, None


def verify_thread(run_dir: Path, run, meta: dict | None = None) -> tuple[bool, str | None]:
    meta = _meta(run_dir) if meta is None else meta
    thread_id = getattr(run, "thread_id", None) or meta.get("thread_id")
    if not isinstance(thread_id, str) or not thread_id.strip():
        return False, "Saved T3 thread identity is unavailable"
    if meta.get("thread_id") and run.thread_id and meta.get("thread_id") != run.thread_id:
        return False, "Saved T3 thread identity does not match this run"
    if meta.get("thread_verified") is False:
        return False, "Saved T3 thread was not verified after dispatch"
    if not _nonempty_directory(run_dir / "state" / "t3"):
        return False, "Saved T3 conversation state is unavailable"
    return True, None


def check_execution_location(
    run, sandbox_checker: Callable[[object], str | None] | None = None
) -> str | None:
    location = getattr(run, "execution_location", "host") or "host"
    if location == "host":
        return None
    if location != "sandbox":
        return "Saved execution location is not supported"
    if not getattr(run, "sandbox_id", None) or not getattr(run, "sandbox_profile", None):
        return "Saved sandbox identity/profile is incomplete"
    if sandbox_checker is None:
        return "Sandbox execution location cannot be verified on this host"
    try:
        problem = sandbox_checker(run)
    except Exception:
        return "Sandbox identity/profile verification failed"
    return str(problem) if problem else None


def inspect_host_recovery(
    root_dir,
    run,
    *,
    sandbox_checker: Callable[[object], str | None] | None = None,
    require_base: bool = True,
) -> RecoveryInspection:
    """Inspect only host-verifiable facts; never contacts a model or provider."""
    root = Path(root_dir)
    try:
        directory = run_directory(root, getattr(run, "id", ""))
    except ValueError:
        return RecoveryInspection(False, False, False, reasons=("Invalid run identity",))
    meta = _meta(directory)
    reasons: list[str] = []
    identity = check_execution_location(run, sandbox_checker)
    if identity:
        reasons.append(identity)
    try:
        artifact_path, artifact_head = host_artifact_reference(root, run.id)
    except InvalidBundleError:
        artifact_path, artifact_head = None, None
    base = getattr(run, "base_commit", None) or meta.get("base_commit")
    if not base and artifact_path:
        try:
            base = host_artifact_base(root, run.id)
        except InvalidBundleError:
            base = None
    if base and not COMMIT_RE.fullmatch(base):
        reasons.append("Run has an invalid recorded base commit")
        checkout_ok, checkout_problem = valid_checkout(directory / "workspace", None)
        if not checkout_ok and checkout_problem:
            reasons.append(checkout_problem)
    else:
        if require_base and not base:
            reasons.append("Run has no recorded base commit")
        checkout_ok, checkout_problem = valid_checkout(directory / "workspace", base)
        if not checkout_ok and checkout_problem:
            reasons.append(checkout_problem)
    conversation_ok, conversation_problem = verify_thread(directory, run, meta)
    if not conversation_ok and conversation_problem:
        reasons.append(conversation_problem)
    return RecoveryInspection(
        resumable=not reasons,
        checkout_survived=checkout_ok,
        conversation_survived=conversation_ok,
        artifact_path=artifact_path,
        artifact_head=artifact_head,
        reasons=tuple(reasons),
    )


def inspection_updates(inspection: RecoveryInspection) -> dict:
    return {
        "checkout_survived": inspection.checkout_survived,
        "conversation_survived": inspection.conversation_survived,
        "artifact_path": inspection.artifact_path,
        "artifact_head": inspection.artifact_head,
    }


def resume_unavailable_message(inspection: RecoveryInspection) -> str:
    detail = inspection.detail or "preserved artifacts could not be verified"
    return (
        f"Resume is unavailable: {detail}. The run is interrupted; use Restart to "
        "rebuild the checkout from the preserved host bundle or recorded base while "
        "keeping publication identity and receipts. No continuation was claimed."
    )
