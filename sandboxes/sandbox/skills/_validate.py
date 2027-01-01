"""Mechanical Shared Agent Skill checks, aligned with `scripts/checks/agent-skills.mjs` (ADR 0243)."""

from __future__ import annotations

from collections.abc import Mapping
import posixpath
import re
from urllib.parse import unquote

_FRONTMATTER = re.compile(r"^---\r?\n([\s\S]*?)\r?\n---(?:\r?\n|$)")
_FIELD = re.compile(r"^([A-Za-z][A-Za-z0-9-]*):\s*(.*)$")
_FENCE = re.compile(r"^[ \t]*```[^\n]*\n[\s\S]*?^[ \t]*```[ \t]*\r?$", re.MULTILINE)
_LINK = re.compile(r"!?\[[^\]]*\]\(([^)\s]+)(?:\s+[\"'][^\"']*[\"'])?\)")
_EXTERNAL = re.compile(r"^(?:[A-Za-z][A-Za-z0-9+.-]*:|#)")
_BLOCK_SCALAR = frozenset({"|", ">", "|-", ">-", "|+", ">+"})


def _strip_fenced_code(text: str) -> str:
    return _FENCE.sub(lambda match: re.sub(r"[^\n]", "", match.group(0)), text)


def _relative_links(text: str) -> list[tuple[str, str | None]]:
    links: list[tuple[str, str | None]] = []
    for match in _LINK.finditer(_strip_fenced_code(text)):
        written = match.group(1).strip()
        if not written or _EXTERNAL.match(written):
            continue
        target = written[1:-1] if written.startswith("<") and written.endswith(">") else written
        target = target.split("#", 1)[0].split("?", 1)[0]
        if not target:
            continue
        if re.search(r"%(?![0-9A-Fa-f]{2})", target):
            links.append((written, None))
            continue
        try:
            links.append((written, unquote(target, encoding="utf-8", errors="strict")))
        except UnicodeDecodeError:
            links.append((written, None))
    return links


def _frontmatter_fields(text: str) -> dict[str, str] | None:
    match = _FRONTMATTER.match(text)
    if not match:
        return None
    lines = re.split(r"\r?\n", match.group(1))
    fields: dict[str, str] = {}
    index = 0
    while index < len(lines):
        line = lines[index]
        field = _FIELD.match(line)
        index += 1
        if not field:
            continue
        key, first = field.group(1), field.group(2).strip()
        if first in _BLOCK_SCALAR:
            parts = []
            while index < len(lines):
                if not re.match(r"^\s+", lines[index]) and lines[index].strip() != "":
                    break
                if lines[index].strip():
                    parts.append(lines[index].strip())
                index += 1
            fields[key] = " ".join(parts)
        else:
            fields[key] = re.sub(r'^["\']|["\']$', "", first)
    return fields


def _codex_allows_implicit_invocation(text: str) -> bool | None:
    lines = [line for line in re.split(r"\r?\n", text) if not re.match(r"^\s*#", line)]
    if not any("allow_implicit_invocation" in line for line in lines):
        return True
    in_policy = False
    for line in lines:
        if re.match(r"^\S", line):
            in_policy = re.match(r"^policy:\s*(?:#.*)?$", line) is not None
        match = (
            re.match(r"^\s+allow_implicit_invocation:\s*(true|false)\s*(?:#.*)?$", line)
            if in_policy
            else None
        )
        if match:
            return match.group(1) == "true"
    return None


def _invocation_errors(relative: str, own_name: str | None, text: str, user_only: set[str]) -> list[str]:
    errors: list[str] = []
    body = _strip_fenced_code(text)
    for name in sorted(user_only):
        if name == own_name:
            continue
        escaped = re.escape(name)
        linked = rf"\[[^\]]*\]\([^)]*(?<![\w-]){escaped}/SKILL\.md[^)]*\)"
        named = rf"[\[`$/]*{escaped}(?![\w-])"
        patterns = (
            re.compile(
                rf"\b(?:invok(?:e|ing)|call(?:ing)?|us(?:e|ing)|run(?:ning)?)"
                rf"(?:\s+(?:the|its|that|this|shared|skill)){{0,3}}\s+(?:{linked}|{named})",
                re.IGNORECASE,
            ),
            re.compile(rf"\bSkill tool\b[^.]{{0,80}}?[\"'`]{escaped}[\"'`]", re.IGNORECASE),
        )
        for pattern in patterns:
            for match in pattern.finditer(body):
                before = body[max(0, match.start() - 60):match.start()]
                if re.search(r"\b(?:never|not|don't|cannot|can't)\s+(?:\w+\s+)?$", before, re.IGNORECASE):
                    continue
                if re.search(
                    r"\b(?:operator|user)(?:\s+(?:can|may|will|must|should|to|then|later))*\s+$",
                    before,
                    re.IGNORECASE,
                ):
                    continue
                line = body.count("\n", 0, match.start()) + 1
                errors.append(
                    f"skills/{relative}:{line}: tells the agent to invoke the user-only skill {name}; "
                    'say "read and follow" its SKILL.md instead'
                )
    return errors


def _decode(files: Mapping[str, bytes], path: str, errors: list[str]) -> str | None:
    try:
        return files[path].decode("utf-8")
    except UnicodeDecodeError:
        errors.append(f"skills/{path}: is not valid UTF-8 text")
        return None


def _valid_path(path: str) -> bool:
    return bool(path) and not path.startswith("/") and "\\" not in path and "\0" not in path and all(
        part not in ("", ".", "..") for part in path.split("/")
    )


def validate_skills_bundle(files: Mapping[str, bytes]) -> list[str]:
    """Return every rule violation in a skill bundle keyed by its path under `config/skills/`."""
    errors: list[str] = []
    good = sorted(path for path in files if _valid_path(path))
    for path in sorted(set(files) - set(good)):
        errors.append(f"skills/{path}: invalid path")
    skills = sorted({path.split("/", 1)[0] for path in good if "/" in path})
    if not skills:
        errors.append("skills/: no skill directories were found")
        return errors
    user_only: set[str] = set()
    for name in skills:
        relative = f"{name}/SKILL.md"
        if relative not in files:
            errors.append(f"skills/{relative}: missing SKILL.md for skill directory {name}")
            continue
        text = _decode(files, relative, errors)
        if text is None:
            continue
        fields = _frontmatter_fields(text)
        if fields is None:
            errors.append(f"skills/{relative}: missing YAML frontmatter")
            continue
        if fields.get("name") != name:
            errors.append(
                f"skills/{relative}: frontmatter name must be {name}, not {fields.get('name') or '(missing)'}"
            )
        if not fields.get("description"):
            errors.append(f"skills/{relative}: frontmatter description is missing or empty")
        invocation = fields.get("disable-model-invocation")
        if invocation is not None and invocation not in ("true", "false"):
            errors.append(f"skills/{relative}: disable-model-invocation must be true or false")
        claude_user_only = invocation == "true"
        codex_relative = f"{name}/agents/openai.yaml"
        implicit: bool | None = True
        if codex_relative in files:
            yaml_text = _decode(files, codex_relative, errors)
            if yaml_text is not None:
                implicit = _codex_allows_implicit_invocation(yaml_text)
        if implicit is None:
            errors.append(
                f"skills/{codex_relative}: declare allow_implicit_invocation as true or false under policy:"
            )
        elif claude_user_only and implicit:
            errors.append(
                f"skills/{relative}: disable-model-invocation: true needs "
                "policy.allow_implicit_invocation: false in agents/openai.yaml"
            )
        elif not claude_user_only and implicit is False:
            errors.append(
                f"skills/{relative}: agents/openai.yaml forbids implicit invocation, so the frontmatter "
                "needs disable-model-invocation: true"
            )
        if claude_user_only or implicit is False:
            user_only.add(name)
    markdown_files = [
        path for path in good
        if path.endswith(".md") and "references" not in path.split("/")
    ]
    for path in markdown_files:
        text = _decode(files, path, errors)
        if text is None:
            continue
        own = path.split("/", 1)[0] if "/" in path else None
        errors.extend(_invocation_errors(path, own, text, user_only))
        for written, target in _relative_links(text):
            if target is None:
                errors.append(f"skills/{path}: invalid link target {written}")
                continue
            resolved = posixpath.normpath(posixpath.join(posixpath.dirname(path), target))
            if target.startswith("/") or resolved == ".." or resolved.startswith("../"):
                errors.append(f"skills/{path}: link escapes the skills/ bundle: {written}")
                continue
            exists = resolved == "." or resolved in files or any(
                candidate.startswith(f"{resolved.rstrip('/')}/") for candidate in files
            )
            if not exists:
                errors.append(f"skills/{path}: broken relative link: {written}")
    return errors
