"""Factory Docs build, publish, and verification helpers and the direct `modal-sandbox infra docs` command."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import httpx

from sandbox._time import utc_now_iso
from sandbox.caddy_wildcard import resolve_apps_base_domain
from sandbox.config import parse_env_file, resolve_factory_root
from sandbox.env_store import resolve_gh_org, resolve_gh_token
from sandbox.vercel._docs import publish_docs_to_vercel, verify_docs_deployment
from sandbox.vercel._errors import VercelError

# Kept for the temporary Cloudflare Pages rollback script and older records.
DEFAULT_CLOUDFLARE_PAGES_PROJECT = "modal-sandboxes-docs"
DEFAULT_CLOUDFLARE_PAGES_BRANCH = "main"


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
    raise RuntimeError("Neither zensical nor mkdocs executable was found on this host.")


def resolve_wrangler_command() -> list[str]:
    """Locates the Wrangler CLI command for Cloudflare Pages upload."""
    if shutil.which("wrangler"):
        return ["wrangler"]
    if shutil.which("npx"):
        return ["npx", "wrangler"]
    raise RuntimeError("Neither wrangler nor npx was found.")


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
        cmd, cwd=str(repo_dir or site_dir.parent), env=env,
        capture_output=True, text=True, check=False,
    )
    _append_process_output(res.stdout, log_cb)
    _append_process_output(res.stderr, log_cb)
    if res.returncode != 0:
        raise RuntimeError(f"Wrangler Cloudflare Pages publish failed with exit code {res.returncode}.")


def _verify_published_docs(
    deployment_id: str,
    target_url: str,
    commit: str,
    *,
    credentials: Any = None,
    api_factory: Callable[..., Any] = None,
    request: Callable[..., httpx.Response] | None = None,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    poll_interval: float = 5.0,
    timeout: float = 600.0,
    verify_timeout: float = 120.0,
    log_cb: Callable[[str], None] | None = None,
) -> None:
    """Waits for one published Vercel deployment to be READY, then verifies deploy-info.json."""
    from sandbox.vercel._client import VercelApi
    from sandbox.vercel._credentials import VercelCredentials, host_vercel_store

    creds = credentials or VercelCredentials(host_vercel_store())
    connection = creds.connection()
    if connection is None:
        raise VercelError("Vercel is not connected. Sign in under Settings → Connections first.", status=401)
    api = (api_factory or VercelApi)(creds.access_token(), team_id=connection.get("team_id"))
    deadline = clock() + timeout
    while True:
        deployment = api.deployment(deployment_id)
        state = str(deployment.get("readyState") or deployment.get("state") or "UNKNOWN").upper()
        if state == "READY":
            break
        if state in {"ERROR", "CANCELED", "CANCELLED"}:
            raise VercelError(f"Vercel documentation deployment {deployment_id} failed ({state}).", status=502)
        if clock() >= deadline:
            raise VercelError(f"Vercel documentation deployment {deployment_id} did not become READY ({state}).", status=504)
        sleep(poll_interval)
    if log_cb:
        log_cb(f"Vercel documentation deployment {deployment_id} is READY; verifying {target_url}.")
    deadline = clock() + verify_timeout
    while True:
        try:
            verify_docs_deployment(target_url, commit, request=request)
            return
        except VercelError as exc:
            if clock() >= deadline:
                raise
            if log_cb:
                log_cb(f"Waiting for {target_url}/deploy-info.json: {exc}")
            sleep(poll_interval)


def execute_docs_publish(
    commit: str,
    *,
    factory_root: Path | None = None,
    env: Mapping[str, str] | None = None,
    log_cb: Callable[[str], None] | None = None,
    checkout_fn: Callable[[Path, str, Mapping[str, str]], Path] | None = None,
    build_fn: Callable[..., Path] = build_docs_site,
    publish_fn: Callable[..., dict[str, Any]] | None = None,
    verify_fn: Callable[[str, str, str], None] | None = None,
    credentials: Any = None,
    api_factory: Callable[..., Any] | None = None,
    request: Callable[..., httpx.Response] | None = None,
    poll_interval: float = 5.0,
    ready_timeout: float = 600.0,
    verify_timeout: float = 120.0,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Checks out one pinned commit, builds strict Zensical docs, publishes to Vercel, and verifies it."""
    from sandbox.deployments._source import checkout, validate_commit

    validate_commit(commit)
    root = factory_root or resolve_factory_root()
    dotenv = parse_env_file(root / ".env") if (root / ".env").is_file() else {}
    # The mounted stack .env is authoritative over the container environment snapshot fixed at creation.
    values = {**os.environ, **dotenv, **(dict(env) if env else {})}
    project_id = (values.get("FACTORY_DOCS_VERCEL_PROJECT_ID") or "").strip()
    if not project_id:
        raise ValueError("FACTORY_DOCS_VERCEL_PROJECT_ID is required on the Factory Host.")
    base = resolve_apps_base_domain(None, dotenv=values)
    target_url = f"https://docs.{base}"
    token = resolve_gh_token()
    org = resolve_gh_org()
    if token:
        values["GH_TOKEN"] = token
    if org:
        values["GH_ORG_NAME"] = org
    log = log_cb or (lambda _line: None)
    with tempfile.TemporaryDirectory(prefix="factory-docs-publish-") as temporary:
        repo_dir = Path(temporary) / "repo"
        (checkout_fn or checkout)(repo_dir, commit, values)
        log(f"Checked out Factory Docs source at {commit[:7]}.")
        site_dir = build_fn(repo_dir, commit=commit, commit_short=commit[:7], log_cb=log_cb)
        published = (publish_fn or publish_docs_to_vercel)(
            site_dir, project_id=project_id, commit=commit, target_url=target_url,
            log_cb=log_cb, credentials=credentials,
        )
        deployment_id = str(published.get("id") or "").strip()
        if not deployment_id:
            raise VercelError("The Vercel docs publish reported no deployment id.")
        (verify_fn or (lambda dep, target, sha: _verify_published_docs(
            dep, target, sha, credentials=credentials, api_factory=api_factory, request=request,
            clock=clock, sleep=sleep, poll_interval=poll_interval, timeout=ready_timeout,
            verify_timeout=verify_timeout, log_cb=log_cb,
        )))(deployment_id, target_url, commit)
    log(f"✅ Factory Docs verified at {target_url} ({commit[:7]}).")
    return {
        "commit": commit, "project_id": project_id, "target_url": target_url,
        "deployment_id": deployment_id, "url": published.get("url"), "verified": True,
    }


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="modal-sandbox infra docs",
        description="Build Factory Docs for one pinned commit and publish and verify it on Vercel.",
    )
    parser.add_argument("--commit", help="Full 40-character commit to build and publish (default: current checkout HEAD).")
    return parser


def _cli_commit(raw: str | None) -> str:
    if raw and raw.strip():
        return raw.strip()
    root = resolve_factory_root()
    try:
        return subprocess.check_output(["git", "-C", str(root), "rev-parse", "HEAD"], text=True, timeout=30).strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def _execute_local(payload: dict[str, Any]) -> dict[str, Any]:
    logs: list[str] = []
    result = execute_docs_publish(
        str(payload.get("commit") or ""), log_cb=logs.append,
    )
    return {**result, "logs": logs}


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    commit = _cli_commit(args.commit)
    from sandbox.deployments._source import validate_commit

    try:
        validate_commit(commit)
    except ValueError:
        parser.error("Pass --commit with a full 40-character commit, or run from a Git checkout.")
    from sandbox.host_operations import run_host_operation

    try:
        result = run_host_operation("docs", {"commit": commit}, local_fn=_execute_local)
    except Exception as exc:  # noqa: BLE001 - CLI reports one safe error
        print(f"❌ Factory Docs deploy failed: {exc}", file=sys.stderr)
        return 1
    for line in result.pop("logs", []) or []:
        print(line)
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
