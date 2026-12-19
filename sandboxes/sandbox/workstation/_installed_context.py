"""Reads the Workstation Context a running Modal sandbox holds now, for the Factory Dashboard's View context.

Three read-only inspections: the installed context files (`workstation.json` and `workstation.md`), the
Workstation Context block inside each managed agent instruction file (the copy the agent reads), and the
Sandbox Orientation Report (`check-sf --context --json`, ADR 0190). A sandbox read is one exec per
inspection and nothing is written. A fact the sandbox cannot establish is reported as unknown (ADR 0189).
"""

from __future__ import annotations

import json
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field

from sandbox.agent_config._compiler import CLAUDE_PATH, CODEX_PATH
from sandbox.apps._models import utc_now_iso
from sandbox.lifecycle import lookup_sandbox
from sandbox.workstation._inject import BEGIN, CONTEXT_JSON_PATH, CONTEXT_MARKDOWN_PATH, END

LAUNCH_RECORD_PATH = "/etc/software-factory-version.json"
WORKSPACE_MARKER_PATH = "/root/.workspace-target-dir"
INSTRUCTION_FILES = (("claude", CLAUDE_PATH), ("codex", CODEX_PATH))
DOCKER_HOME = "/sandbox"
DOCKER_CONTEXT_JSON_PATH = "/sandbox/.config/software-factory/workstation.json"
DOCKER_CONTEXT_MARKDOWN_PATH = "/sandbox/.config/software-factory/workstation.md"
DOCKER_INSTRUCTION_FILES = (
    ("claude", "/sandbox/.claude/CLAUDE.md"),
    ("codex", "/sandbox/.codex/AGENTS.md"),
)
CONTEXT_HEADING = "## Workstation Context"
PROBE_TIMEOUT_SECS = 20
ORIENTATION_TIMEOUT_SECS = 60

# Runs inside the sandbox as `python3 -c` with the spec as JSON in argv[1]. It reads files and prints JSON.
_PROBE_SCRIPT = r"""
import json, os, sys

spec = json.loads(sys.argv[1])


def read(path):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return {"present": True, "text": handle.read(), "error": None}
    except FileNotFoundError:
        return {"present": False, "text": None, "error": None}
    except (OSError, UnicodeDecodeError) as exc:
        return {"present": True, "text": None, "error": str(exc)}


def document_mapping(raw):
    if raw["text"] is None:
        return None
    try:
        data = json.loads(raw["text"])
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def block(text):
    begin = text.find(spec["begin"])
    end = text.find(spec["end"], begin) if begin >= 0 else -1
    if begin >= 0 and end >= 0:
        body = text[begin + len(spec["begin"]):end]
        return body[1:] if body.startswith("\n") else body
    start = text.find(spec["heading"])
    if start < 0:
        return None
    rest = text[start:]
    following = rest.find("\n## ", len(spec["heading"]))
    if following >= 0:
        rest = rest[:following]
    return rest.rstrip("\n") + "\n"


def is_dir(path):
    try:
        return os.path.isdir(path)
    except OSError:
        return False


stored_json = read(spec["stored_json"])
stored_markdown = read(spec["stored_markdown"])
stored_document = document_mapping(stored_json)


def target_dir():
    candidates = []
    record_path = spec.get("launch_record")
    record = read(record_path) if record_path else {"text": None}
    document = document_mapping(record)
    if isinstance(document, dict) and isinstance(document.get("target_dir"), str):
        candidates.append(document["target_dir"])
    marker_path = spec.get("workspace_marker")
    marker = read(marker_path) if marker_path else {"text": None}
    if marker["text"] is not None and marker["text"].strip():
        candidates.append(marker["text"].strip())
    home = spec.get("home")
    if home:
        repository = stored_document.get("repository") if isinstance(stored_document, dict) else None
        if isinstance(repository, str):
            name = repository.strip().rstrip("/").rsplit("/", 1)[-1]
            if name:
                candidates.append(os.path.join(home, name))
        candidates.append(os.path.join(home, "workspace"))
    return next((path for path in candidates if is_dir(path)), None)


instructions = []
for item in spec["instructions"]:
    found = read(item["path"])
    instructions.append({
        "agent": item["agent"],
        "path": item["path"],
        "present": found["present"],
        "error": found["error"],
        "block": None if found["text"] is None else block(found["text"]),
    })
print(json.dumps({
    "stored_json": stored_json,
    "stored_markdown": stored_markdown,
    "instructions": instructions,
    "target_dir": target_dir(),
}))
""".strip()

InstructionState = Literal["matches", "differs", "no_block", "file_missing", "unknown"]


class StoredWorkstationContext(BaseModel):
    """The context files the sandbox holds: `workstation.json` as a document and its Markdown copy."""

    json_path: str | None = None
    markdown_path: str | None = None
    document: dict[str, Any] | None = None
    markdown: str | None = None
    error: str | None = None


class InstructionCopy(BaseModel):
    """The Workstation Context block inside one managed agent instruction file, as the agent reads it."""

    agent: str
    path: str
    state: InstructionState
    markdown: str | None = None
    error: str | None = None


class OrientationReport(BaseModel):
    """`check-sf --context --json` from the sandbox, or the reason it could not be read."""

    report: dict[str, Any] | None = None
    error: str | None = None


class SandboxContextResponse(BaseModel):
    """Response payload for `GET /api/sandboxes/{sandbox_id}/context`."""

    sandbox_id: str
    available: bool
    reason: str | None = None
    observed_at: str | None = None
    inspected_from: str | None = None
    workstation: StoredWorkstationContext | None = None
    instructions: list[InstructionCopy] = Field(default_factory=list)
    orientation: OrientationReport | None = None


def _run(sb: Any, args: tuple[str, ...], *, timeout: int, workdir: str | None = None) -> tuple[int, str, str]:
    proc = sb.exec(*args, timeout=timeout, workdir=workdir)
    code = proc.wait()
    return code, proc.stdout.read() or "", proc.stderr.read() or ""


def _layout(backend: str) -> dict[str, Any]:
    if backend == "docker":
        return {
            "stored_json": DOCKER_CONTEXT_JSON_PATH,
            "stored_markdown": DOCKER_CONTEXT_MARKDOWN_PATH,
            "instructions": DOCKER_INSTRUCTION_FILES,
            "launch_record": None,
            "workspace_marker": None,
            "home": DOCKER_HOME,
        }
    return {
        "stored_json": CONTEXT_JSON_PATH,
        "stored_markdown": CONTEXT_MARKDOWN_PATH,
        "instructions": INSTRUCTION_FILES,
        "launch_record": LAUNCH_RECORD_PATH,
        "workspace_marker": WORKSPACE_MARKER_PATH,
        "home": None,
    }


def _probe(sb: Any, layout: dict[str, Any]) -> dict[str, Any]:
    spec = {
        "begin": BEGIN,
        "end": END,
        "heading": CONTEXT_HEADING,
        "stored_json": layout["stored_json"],
        "stored_markdown": layout["stored_markdown"],
        "instructions": [{"agent": agent, "path": path} for agent, path in layout["instructions"]],
        "launch_record": layout["launch_record"],
        "workspace_marker": layout["workspace_marker"],
        "home": layout["home"],
    }
    code, out, err = _run(sb, ("python3", "-c", _PROBE_SCRIPT, json.dumps(spec)), timeout=PROBE_TIMEOUT_SECS)
    if code != 0:
        raise RuntimeError(err.strip() or f"probe exited with status {code}")
    try:
        data = json.loads(out)
    except ValueError as exc:
        raise RuntimeError("the probe printed no readable context") from exc
    if not isinstance(data, dict):
        raise RuntimeError("the probe printed no readable context")
    return data


def _stored(probe: dict[str, Any], layout: dict[str, Any]) -> StoredWorkstationContext:
    problems: list[str] = []
    document: dict[str, Any] | None = None
    json_path: str = layout["stored_json"]
    markdown_path: str = layout["stored_markdown"]
    raw_json = probe["stored_json"]
    if not raw_json["present"]:
        problems.append(f"{json_path} is not installed.")
    elif raw_json["error"]:
        problems.append(f"{json_path} is unreadable: {raw_json['error']}")
    else:
        try:
            parsed = json.loads(raw_json["text"])
        except ValueError:
            problems.append(f"{json_path} is not valid JSON.")
        else:
            if isinstance(parsed, dict):
                document = parsed
            else:
                problems.append(f"{json_path} is not a JSON object.")
    markdown: str | None = None
    raw_markdown = probe["stored_markdown"]
    if not raw_markdown["present"]:
        problems.append(f"{markdown_path} is not installed.")
    elif raw_markdown["error"]:
        problems.append(f"{markdown_path} is unreadable: {raw_markdown['error']}")
    else:
        markdown = raw_markdown["text"]
    return StoredWorkstationContext(
        json_path=json_path, markdown_path=markdown_path,
        document=document, markdown=markdown, error=" ".join(problems) or None,
    )


def _same_text(left: str, right: str) -> bool:
    return left.replace("\r\n", "\n").strip() == right.replace("\r\n", "\n").strip()


def _instruction(entry: dict[str, Any], stored_markdown: str | None) -> InstructionCopy:
    agent, path = entry["agent"], entry["path"]
    if not entry["present"]:
        return InstructionCopy(agent=agent, path=path, state="file_missing")
    if entry["error"]:
        return InstructionCopy(agent=agent, path=path, state="unknown", error=f"{path} is unreadable: {entry['error']}")
    block = entry["block"]
    if block is None:
        return InstructionCopy(agent=agent, path=path, state="no_block")
    if stored_markdown is None:
        return InstructionCopy(agent=agent, path=path, state="unknown", markdown=block)
    same = _same_text(block, stored_markdown)
    return InstructionCopy(agent=agent, path=path, state="matches" if same else "differs", markdown=block)


def _orientation(sb: Any, workdir: str | None) -> OrientationReport:
    try:
        code, out, err = _run(
            sb, ("check-sf", "--context", "--json"), timeout=ORIENTATION_TIMEOUT_SECS, workdir=workdir
        )
    except Exception as exc:
        return OrientationReport(error=f"check-sf could not run in the sandbox: {exc}")
    if code != 0:
        detail = (err.strip() or out.strip() or f"exit status {code}")[-500:]
        return OrientationReport(error=f"check-sf exited with status {code}: {detail}")
    try:
        report = json.loads(out)
    except ValueError:
        return OrientationReport(error="check-sf did not print a JSON report.")
    if not isinstance(report, dict):
        return OrientationReport(error="check-sf did not print a JSON object.")
    return OrientationReport(report=report)


def _backend(sandbox_id: str) -> str:
    from sandbox.apps._store import get_default_store
    from sandbox.sandbox_backend import sandbox_backend

    return sandbox_backend(get_default_store(), sandbox_id)


def _handle(sandbox_id: str, profile: str | None, *, backend: str | None = None) -> Any:
    """The exec and liveness handle of the sandbox's own backend: a Docker Cloud sandbox, else its Modal sandbox."""
    if (backend or _backend(sandbox_id)) == "docker":
        from sandbox.docker._access import DockerSandbox
        from sandbox.docker._errors import DockerError, DockerNotFound

        try:
            return DockerSandbox(sandbox_id)
        except DockerNotFound as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except DockerError as exc:
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc
    sb, _, error_msg = lookup_sandbox(sandbox_id, profile=profile)
    if sb is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=error_msg or f"Sandbox '{sandbox_id}' not found.",
        )
    return sb


def read_installed_context(sandbox_id: str, profile: str | None = None) -> SandboxContextResponse:
    """Reads what a running sandbox holds now. A stopped sandbox is reported unavailable and is not inspected."""
    backend = _backend(sandbox_id)
    sb = _handle(sandbox_id, profile, backend=backend)
    if sb.poll() is not None:
        return SandboxContextResponse(sandbox_id=sandbox_id, available=False, reason="Sandbox is not running.")
    layout = _layout(backend)
    try:
        probe = _probe(sb, layout)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Could not read the Workstation Context from the sandbox: {exc}",
        ) from exc
    stored = _stored(probe, layout)
    workdir = probe["target_dir"] if isinstance(probe.get("target_dir"), str) else None
    return SandboxContextResponse(
        sandbox_id=sandbox_id,
        available=True,
        observed_at=utc_now_iso(),
        inspected_from=workdir,
        workstation=stored,
        instructions=[_instruction(entry, stored.markdown) for entry in probe["instructions"]],
        orientation=_orientation(sb, workdir),
    )


installed_context_router = APIRouter(tags=["workstation"])


@installed_context_router.get("/api/sandboxes/{sandbox_id}/context", response_model=SandboxContextResponse)
def api_read_installed_context(
    sandbox_id: str,
    profile: str | None = Query(None, description="Owning profile name"),
) -> SandboxContextResponse:
    """Reads the Workstation Context and Sandbox Orientation Report of a running Modal or Docker Cloud sandbox. Read-only."""
    return read_installed_context(sandbox_id, profile=profile)
