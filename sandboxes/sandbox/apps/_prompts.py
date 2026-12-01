"""Slug, title, URL, and prompt construction helpers for Factory Apps."""

from __future__ import annotations

import re
from typing import Literal
from urllib.parse import quote

AppTemplateKind = Literal["nextjs", "blank"]

MAX_SLUG_LENGTH = 42
MAX_TITLE_LENGTH = 60
GENERIC_REPO_OPEN_PROMPT = "Repository workspace is ready. Inspect the project briefly and wait for my instructions."


def _sanitize_slug(raw: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "-", raw.lower()).strip("-")
    if not cleaned:
        cleaned = "factory-app"
    if cleaned[0].isdigit():
        cleaned = f"app-{cleaned}"
    return cleaned[:MAX_SLUG_LENGTH].rstrip("-") or "factory-app"


def _bare_repo_name(repo: str | None) -> str:
    if not repo:
        return ""
    clean = repo.strip().rstrip("/")
    if "/" in clean:
        clean = clean.rsplit("/", 1)[-1]
    if clean.lower().endswith(".git"):
        clean = clean[:-4]
    return clean


def derive_app_slug(
    prompt: str,
    explicit_name: str | None = None,
    existing_slugs: set[str] | None = None,
    repo: str | None = None,
) -> str:
    """Derives a unique filesystem/sandbox-safe slug from explicit_name, repo, or prompt."""
    if explicit_name and explicit_name.strip():
        base = _sanitize_slug(explicit_name.strip())
    elif repo and _bare_repo_name(repo):
        base = _sanitize_slug(_bare_repo_name(repo))
    else:
        first_line = next((line.strip() for line in prompt.splitlines() if line.strip()), "")
        words = re.findall(r"[a-zA-Z0-9]+", first_line)[:5]
        base = _sanitize_slug("-".join(words)) if words else "factory-app"

    used = existing_slugs or set()
    if base not in used:
        return base

    suffix_num = 2
    while True:
        suffix = f"-{suffix_num}"
        candidate = f"{base[:MAX_SLUG_LENGTH - len(suffix)].rstrip('-')}{suffix}"
        if candidate not in used:
            return candidate
        suffix_num += 1


def derive_app_title(
    prompt: str,
    explicit_name: str | None = None,
    repo: str | None = None,
) -> str:
    """Derives a concise single-line title from explicit_name, prompt, or repo."""
    raw = explicit_name.strip() if explicit_name and explicit_name.strip() else ""
    if not raw:
        raw = next((line.strip() for line in prompt.splitlines() if line.strip()), "")
    if not raw and repo:
        raw = _bare_repo_name(repo) or repo.strip()
    if not raw:
        raw = "Untitled App"
    raw = re.sub(r"\s+", " ", raw)
    if len(raw) <= MAX_TITLE_LENGTH:
        return raw
    return raw[: MAX_TITLE_LENGTH - 3].rstrip() + "..."


def derive_worktree_branch(slug: str, app_id: str) -> str:
    """Builds a unique Git branch name for a Factory App worktree inside a shared repo clone."""
    suffix = re.sub(r"[^a-z0-9]+", "", app_id.lower())[-6:] or "wt"
    prefix = _sanitize_slug(slug)[:28].strip("-") or "app"
    return f"sf/{prefix}-{suffix}"


GRILL_WITH_DOCS_MENTION = "$grill-with-docs"


def build_initial_thread_prompt(
    raw_prompt: str,
    *,
    template: AppTemplateKind,
    app_dir: str,
    dev_port: int | None = None,
    web_app: bool = True,
    repo: str | None = None,
    grill_with_docs: bool = False,
) -> str:
    """Builds the T3 starter prompt: run-app instructions when web_app, a skill mention when asked.

    The mention makes the agent run the workspace's own grill-with-docs skill on the operator's
    prompt first. With no prompt there is nothing to grill, so the thread stays as it would be.
    """
    prompt = _with_run_app_instructions(raw_prompt, template=template, app_dir=app_dir, dev_port=dev_port, web_app=web_app, repo=repo)
    if grill_with_docs and raw_prompt.strip():
        return f"{GRILL_WITH_DOCS_MENTION} {prompt}"
    return prompt


def _with_run_app_instructions(
    raw_prompt: str,
    *,
    template: AppTemplateKind,
    app_dir: str,
    dev_port: int | None,
    web_app: bool,
    repo: str | None,
) -> str:
    clean_prompt = raw_prompt.strip()
    if not web_app:
        return clean_prompt

    if repo:
        if dev_port is not None:
            instruction = (
                f"use the run-app workflow in {app_dir}: start the web app server "
                f"(using port {dev_port}, e.g. `PORT={dev_port}`) and open "
                f"http://localhost:{dev_port} in the T3 Code browser so the live preview is open."
            )
        else:
            instruction = (
                f"use the run-app workflow in {app_dir}: start the web app server "
                "and open its localhost URL in the T3 Code browser so the live preview is open."
            )
        if not clean_prompt:
            return f"In {app_dir}, {instruction}"
        return f"{clean_prompt}\n\nOnce done, {instruction}"

    if template == "nextjs":
        if dev_port is not None:
            suffix = (
                f"Once built and verified in {app_dir}, use the run-app workflow: "
                f"run `pnpm run dev` (already configured on port {dev_port}) and open "
                f"http://localhost:{dev_port} in the T3 Code browser so the live preview is open."
            )
        else:
            suffix = (
                f"Once built and verified in {app_dir}, use the run-app workflow: "
                "run `pnpm run dev` and open its localhost URL in the T3 Code browser so the live preview is open."
            )
    else:
        if dev_port is not None:
            suffix = (
                f"Workspace is initialized at {app_dir}. Once built, start the local web server "
                f"on port {dev_port} (e.g. `PORT={dev_port}`) and open http://localhost:{dev_port} "
                "in the T3 Code browser so the live preview is open."
            )
        else:
            suffix = (
                f"Workspace is initialized at {app_dir}. Once built, start the local web server "
                "and open its localhost URL in the T3 Code browser so the live preview is open."
            )
    if not clean_prompt:
        return suffix
    return f"{clean_prompt}\n\n{suffix}"


def build_direct_chat_url(
    t3_url: str,
    environment_id: str,
    thread_id: str,
    token: str | None = None,
) -> str:
    """Builds the direct T3 Web chat route, optionally attaching a one-time pairing fragment."""
    base = (
        f"{t3_url.rstrip('/')}/"
        f"{quote(environment_id, safe='')}/"
        f"{quote(thread_id, safe='')}"
    )
    if token:
        return f"{base}#token={quote(token, safe='')}"
    return base
