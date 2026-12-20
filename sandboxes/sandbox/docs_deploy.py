"""Factory Docs build and deploy endpoints: strict Zensical build, Vercel prebuilt upload."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from typing import Callable, Literal

from fastapi import APIRouter, status
from pydantic import BaseModel, Field

from sandbox._deploy_state import clone_latest_main, read_full_head_commit
from sandbox._deploy_state import utc_now_iso
from sandbox.caddy_wildcard import resolve_apps_base_domain
from sandbox.deployments._progress import WaitingCheckpoint
from sandbox.env_store import resolve_gh_org, resolve_gh_token
from sandbox._deployment_forwarding import forward_deployment
from sandbox.vercel._docs import publish_docs_to_vercel, refresh_docs_deployment

DocsDeployStatus = Literal["queued", "cloning", "building", "waiting", "deploying", "ready", "failed"]

# Kept for the temporary Cloudflare Pages rollback script and older records.
DEFAULT_CLOUDFLARE_PAGES_PROJECT = "modal-sandboxes-docs"
DEFAULT_CLOUDFLARE_PAGES_BRANCH = "main"

docs_deploy_router = APIRouter(tags=["docs-deploy"])


class DocsDeployRecord(BaseModel):
    """Durable state record for a Control-Plane-triggered documentation deployment."""

    deploy_id: str
    status: DocsDeployStatus = "queued"
    current_label: str = "Queued documentation deploy (Vercel)"
    target_url: str | None = None
    project_name: str | None = None
    branch: str | None = None
    commit: str | None = None
    commit_short: str | None = None
    logs: list[str] = Field(default_factory=list)
    error: str | None = None
    config_secret: str | None = None
    recovery_required: bool = False
    recovery_command: str | None = None
    waiting_checkpoint: WaitingCheckpoint | None = None
    created_at: str = Field(default_factory=utc_now_iso)
    updated_at: str = Field(default_factory=utc_now_iso)


class DocsDeployStatusResponse(BaseModel):
    """Response returned by GET /api/docs/deploy."""

    deploy: DocsDeployRecord | None = None


def resolve_docs_builder() -> str:
    """Locates Zensical (or MkDocs fallback) executable for strict documentation compilation."""
    python_bin_dir = Path(sys.executable).resolve().parent
    candidates = [
        python_bin_dir / "zensical",
        Path("/usr/local/bin/zensical"),
        python_bin_dir / "mkdocs",
        Path("/usr/local/bin/mkdocs"),
    ]
    for cand in candidates:
        if cand.is_file():
            return str(cand)
    for name in ("zensical", "mkdocs"):
        found = shutil.which(name)
        if found:
            return found
    raise RuntimeError("Neither zensical nor mkdocs executable was found in Control Plane worker image.")


def resolve_wrangler_command() -> list[str]:
    """Locates the Wrangler CLI command for Cloudflare Pages upload."""
    if shutil.which("wrangler"):
        return ["wrangler"]
    if shutil.which("npx"):
        return ["npx", "wrangler"]
    raise RuntimeError("Neither wrangler nor npx was found in Control Plane worker image.")


def write_deploy_info_json(
    site_dir: Path,
    *,
    commit: str,
    commit_short: str,
    deployed_at: str | None = None,
) -> Path:
    """Writes static deploy-info.json metadata into the compiled documentation site/ output."""
    info_path = site_dir / "deploy-info.json"
    payload = {
        "commit": commit,
        "commit_short": commit_short,
        "deployed_at": deployed_at or utc_now_iso(),
    }
    info_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return info_path


def _append_process_output(output: str, log_cb: Callable[[str], None] | None) -> None:
    if not log_cb or not output:
        return
    for raw_line in output.splitlines():
        line = raw_line.rstrip()
        if line:
            log_cb(line)


def build_docs_site(
    repo_dir: Path,
    *,
    commit: str,
    commit_short: str,
    log_cb: Callable[[str], None] | None = None,
) -> Path:
    """Compiles mkdocs.yml + docs/ in strict mode and writes /deploy-info.json into site/."""
    builder = resolve_docs_builder()
    if log_cb:
        log_cb(f"Building documentation with {Path(builder).name} (strict mode)...")
    res = subprocess.run(
        [builder, "build", "--strict", "-f", str(repo_dir / "mkdocs.yml")],
        cwd=str(repo_dir),
        capture_output=True,
        text=True,
        check=False,
    )
    _append_process_output(res.stdout, log_cb)
    _append_process_output(res.stderr, log_cb)
    if res.returncode != 0:
        raise RuntimeError(f"Documentation build failed with exit code {res.returncode}.")

    site_dir = repo_dir / "site"
    if not site_dir.is_dir():
        raise RuntimeError("Documentation build completed without generating site/ output directory.")

    write_deploy_info_json(site_dir, commit=commit, commit_short=commit_short)
    if log_cb:
        log_cb(f"Built site/ and wrote deploy-info.json ({commit_short}).")
    return site_dir


def publish_docs_to_cloudflare(
    site_dir: Path,
    *,
    project_name: str,
    branch: str,
    account_id: str,
    api_token: str,
    repo_dir: Path | None = None,
    log_cb: Callable[[str], None] | None = None,
) -> None:
    """Uploads compiled static site/ to Cloudflare Pages using Wrangler."""
    wrangler_cmd = resolve_wrangler_command()
    if log_cb:
        log_cb(f"Publishing site/ to Cloudflare Pages project '{project_name}' (branch '{branch}')...")
    env = dict(os.environ)
    env["CI"] = "1"
    env["CLOUDFLARE_ACCOUNT_ID"] = account_id
    env["CLOUDFLARE_API_TOKEN"] = api_token
    cmd = [
        *wrangler_cmd,
        "pages",
        "deploy",
        str(site_dir),
        f"--project-name={project_name}",
        f"--branch={branch}",
        "--commit-dirty=true",
    ]
    res = subprocess.run(
        cmd,
        cwd=str(repo_dir or site_dir.parent),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    _append_process_output(res.stdout, log_cb)
    _append_process_output(res.stderr, log_cb)
    if res.returncode != 0:
        raise RuntimeError(f"Wrangler Cloudflare Pages publish failed with exit code {res.returncode}.")


def execute_docs_deploy(
    deploy_id: str,
    *,
    store: Any = None,
    clone_fn: Callable[..., str] | None = None,
    build_fn: Callable[..., Path] | None = None,
    publish_fn: Callable[..., dict | None] | None = None,
    refresh_fn: Callable[..., tuple[str, WaitingCheckpoint, str | None]] | None = None,
) -> DocsDeployRecord:
    """Executes one queued documentation build and Vercel deployment job."""
    from sandbox.apps._store import get_default_store

    active_store = store or get_default_store()
    record = active_store.jobs("docs").get(deploy_id)
    if record is None:
        raise KeyError(f"Documentation deploy '{deploy_id}' not found.")

    logs: list[str] = []
    flushed_count = 0

    def _log(msg: str) -> None:
        logs.append(msg)

    def _take_new_logs() -> list[str]:
        nonlocal flushed_count
        new_items = logs[flushed_count:]
        flushed_count = len(logs)
        return new_items

    def _update_waiting(checkpoint: WaitingCheckpoint, label: str, *, error: str | None = None,
                        append_logs: list[str] | None = None):
        return active_store.jobs("docs").update(
            deploy_id, status="waiting", waiting_checkpoint=checkpoint, error=error,
            current_label=label, append_logs=append_logs,
        )

    tmp_dir = Path(tempfile.mkdtemp(prefix="sf-docs-deploy-"))
    try:
        raw_checkpoint = getattr(record, "waiting_checkpoint", None)
        if raw_checkpoint is not None:
            checkpoint = WaitingCheckpoint.model_validate(raw_checkpoint)
            if checkpoint.refresh_requested_at:
                outcome, updated, error = (refresh_fn or refresh_docs_deployment)(checkpoint)
                _log(f"Refreshing Factory Docs deployment status: {updated.provider_state or updated.wait_kind}")
                if outcome == "ready":
                    target = checkpoint.plan.get("target_url") or record.target_url
                    _log(f"✅ Factory Docs verified at {target} ({checkpoint.commit[:7]}).")
                    return active_store.jobs("docs").update(
                        deploy_id, status="ready",
                        target_url=target,
                        project_name=checkpoint.plan.get("project_id") or record.project_name,
                        commit=checkpoint.commit, commit_short=checkpoint.commit[:7],
                        waiting_checkpoint=None, current_label=f"Live at {target}",
                        append_logs=_take_new_logs(), error=None,
                    )
                if outcome == "failed":
                    message = error or updated.error or "Factory Docs deployment failed."
                    return active_store.jobs("docs").update(
                        deploy_id, status="failed", waiting_checkpoint=updated.touched(error=message),
                        current_label="Deployment failed", error=message,
                        append_logs=[*_take_new_logs(), f"❌ {message}"],
                    )
                label = (
                    "Waiting for Vercel deployment "
                    f"({checkpoint.commit[:7]}) — Refresh deployment status"
                )
                return _update_waiting(
                    updated, label, error=updated.error,
                    append_logs=_take_new_logs() or None,
                )

        from sandbox.release_channel import official_release_mode

        official = official_release_mode(dict(os.environ))
        org_name = (resolve_gh_org() or "").strip()
        gh_token = "" if official and clone_fn is not None else resolve_gh_token()
        if not official and (not org_name or not gh_token):
            raise ValueError("A GitHub organization and token are required: set them under GitHub access in Factory Settings > Connections.")

        project_id = (os.environ.get("FACTORY_DOCS_VERCEL_PROJECT_ID") or "").strip()
        if not project_id:
            raise ValueError(
                "FACTORY_DOCS_VERCEL_PROJECT_ID is required in the deployment configuration snapshot."
            )

        clean_base = resolve_apps_base_domain(None, dotenv=dict(os.environ))
        target_url = f"https://docs.{clean_base}"
        project_name = project_id
        branch = None

        active_store.jobs("docs").update(
            deploy_id,
            status="cloning",
            target_url=target_url,
            project_name=project_name,
            branch=branch,
            current_label="Cloning latest main from GitHub",
        )

        repo_dir = tmp_dir / "repo"
        commit_short = (clone_fn or clone_latest_main)(repo_dir, org_name=org_name, gh_token=gh_token)
        commit_full = read_full_head_commit(repo_dir, commit_short)
        if official and len(commit_full) != 40:
            commit_full = str(getattr(record, "commit", "") or "").strip()
        _log(f"Cloned the pinned Factory Docs source ({commit_short}).")

        active_store.jobs("docs").update(
            deploy_id,
            status="building",
            commit=commit_full,
            commit_short=commit_short,
            current_label=f"Building documentation ({commit_short})",
            append_logs=_take_new_logs(),
        )

        site_dir = (build_fn or build_docs_site)(
            repo_dir,
            commit=commit_full,
            commit_short=commit_short,
            log_cb=_log,
        )

        active_store.jobs("docs").update(
            deploy_id,
            status="deploying",
            current_label=f"Publishing {commit_short} to docs.{clean_base}",
            append_logs=_take_new_logs() or None,
        )

        published = (publish_fn or publish_docs_to_vercel)(
            site_dir,
            project_id=project_id,
            commit=commit_full,
            target_url=target_url,
            repo_dir=repo_dir,
            log_cb=_log,
        )
        if isinstance(published, dict):
            deployment_id = str(published.get("id") or "").strip()
            state = str(published.get("state") or "unknown").upper()
            deployment_plan: dict[str, str] = {"project_id": project_id, "target_url": target_url}
            if published.get("url"):
                deployment_plan["url"] = str(published["url"])
            checkpoint = WaitingCheckpoint.create(
                wait_kind="deployment", kind="docs", stack="docs", commit=commit_full,
                plan=deployment_plan, deployment_ids={"docs": deployment_id} if deployment_id else {},
                deployment_commits={"docs": commit_full}, deployment_states={"docs": state},
                provider_state=state,
            )
            _log(
                f"Vercel deployment {deployment_id or '(no id)'} submitted ({state}); "
                "waiting for explicit Refresh deployment status."
            )
            return active_store.jobs("docs").update(
                deploy_id, status="waiting", waiting_checkpoint=checkpoint,
                target_url=target_url, project_name=project_name, branch=branch,
                commit=commit_full, commit_short=commit_short,
                current_label=f"Waiting for Vercel deployment ({commit_short}) — Refresh deployment status",
                append_logs=_take_new_logs(), error=None,
            )
        _log(f"✅ Factory Docs deployed to {target_url} (Vercel project: {project_id}).")
        return active_store.jobs("docs").update(
            deploy_id, status="ready", target_url=target_url, project_name=project_name,
            branch=branch, commit=commit_full, commit_short=commit_short,
            waiting_checkpoint=None, current_label=f"Live at {target_url}",
            append_logs=_take_new_logs(), error=None,
        )
    except Exception as exc:
        err_msg = f"❌ {exc}"
        return active_store.jobs("docs").update(
            deploy_id,
            status="failed",
            current_label="Deployment failed",
            error=str(exc),
            append_logs=[*_take_new_logs(), err_msg],
        )
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


@docs_deploy_router.post(
    "/api/docs/deploy",
    response_model=DocsDeployRecord,
    status_code=status.HTTP_202_ACCEPTED,
)
def api_trigger_docs_deploy() -> DocsDeployRecord:
    """Queues an async Zensical build and Vercel deployment from GitHub main."""
    return DocsDeployRecord.model_validate(forward_deployment("/api/docs/deploy", method="POST"))


@docs_deploy_router.get(
    "/api/docs/deploy",
    response_model=DocsDeployStatusResponse,
)
def api_get_latest_docs_deploy() -> DocsDeployStatusResponse:
    """Returns the latest documentation deployment record, if one exists."""
    return DocsDeployStatusResponse.model_validate(forward_deployment("/api/docs/deploy"))


@docs_deploy_router.get(
    "/api/docs/deploy/{deploy_id}",
    response_model=DocsDeployRecord,
)
def api_get_docs_deploy(deploy_id: str) -> DocsDeployRecord:
    """Returns current durable status and logs for one documentation deployment."""
    return DocsDeployRecord.model_validate(forward_deployment(f"/api/docs/deploy/{deploy_id}"))


class DocsRefreshRequest(BaseModel):
    action: Literal["build", "deployment"]


@docs_deploy_router.post(
    "/api/docs/deploy/{deploy_id}/refresh",
    response_model=DocsDeployRecord,
    status_code=status.HTTP_202_ACCEPTED,
)
def api_refresh_docs_deploy(deploy_id: str, payload: DocsRefreshRequest) -> DocsDeployRecord:
    """Queue one explicit kind-scoped Factory Docs Refresh continuation."""
    return DocsDeployRecord.model_validate(forward_deployment(
        f"/api/docs/deploy/{deploy_id}/refresh", method="POST", payload=payload.model_dump(),
    ))
