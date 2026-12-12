"""Carry a Workstation Context into the files and environment agents read."""

from __future__ import annotations

import json

from ._context import WorkstationContext

BEGIN = "<!-- BEGIN workstation-context -->"
END = "<!-- END workstation-context -->"
CONTEXT_MARKDOWN_PATH = "/etc/factory/workstation.md"
CONTEXT_JSON_PATH = "/etc/factory/workstation.json"


def context_markdown(context: WorkstationContext) -> str:
    return f"{BEGIN}\n{context.markdown()}{END}\n"


def append_context(existing: str, context: WorkstationContext) -> str:
    """Add the context block once, replacing an earlier factory block."""
    text = existing or ""
    start = text.find(BEGIN)
    end = text.find(END)
    if start >= 0 and end > start:
        text = text[:start] + text[end + len(END):].lstrip("\n")
    block = context_markdown(context)
    return (text.rstrip() + "\n\n" + block) if text.strip() else block


def context_files(context: WorkstationContext) -> dict[str, str]:
    """The canonical JSON and Markdown files every workstation writes."""
    return {
        CONTEXT_JSON_PATH: json.dumps(context.document(), indent=2, sort_keys=True) + "\n",
        CONTEXT_MARKDOWN_PATH: context.markdown(),
    }


def opencode_settings(settings: dict, context: WorkstationContext) -> dict:
    """Point OpenCode at the canonical context file without dropping existing instructions."""
    merged = json.loads(json.dumps(settings))
    instructions = merged.get("instructions")
    if not isinstance(instructions, list):
        instructions = []
    if CONTEXT_MARKDOWN_PATH not in instructions:
        instructions.append(CONTEXT_MARKDOWN_PATH)
    merged["instructions"] = instructions
    return merged
