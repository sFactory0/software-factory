"""GitHub Actions image workflow dispatch, one-shot status queries, and bounded CLI wait."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Callable, Mapping

import httpx


def parse_gh_timestamp(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def github_headers(gh_token: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {gh_token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }


def dispatch_workflow(
    client: httpx.Client,
    *,
    owner: str,
    repo: str,
    workflow_file: str,
    inputs: Mapping[str, str],
    ref: str,
    gh_token: str,
    label: str,
    log: Callable[[str], None],
) -> datetime:
    """Dispatches one workflow and returns the time its run is matched from."""
    dispatched_at = datetime.now(timezone.utc) - timedelta(seconds=10)
    base_api = f"https://api.github.com/repos/{owner}/{repo}/actions/workflows/{workflow_file}"

    log(f"==> Triggering GitHub Actions build ({workflow_file}) for {label}...")
    dispatch_resp = client.post(
        f"{base_api}/dispatches",
        headers=github_headers(gh_token),
        json={"ref": ref, "inputs": dict(inputs)},
        timeout=30,
    )
    if dispatch_resp.status_code not in (201, 204):
        raise RuntimeError(
            f"Failed dispatching GitHub Actions workflow '{workflow_file}' "
            f"(HTTP {dispatch_resp.status_code}): {dispatch_resp.text.strip()}"
        )
    return dispatched_at


def find_workflow_run_once(
    client: httpx.Client,
    *,
    owner: str,
    repo: str,
    workflow_file: str,
    gh_token: str,
    dispatched_at: datetime,
    run_id: int | None = None,
    prefer_run_id: int | None = None,
) -> dict | None:
    """Queries GitHub once for the run, matching the first dispatched at or after ``dispatched_at``."""
    headers = github_headers(gh_token)
    if run_id is not None:
        response = client.get(
            f"https://api.github.com/repos/{owner}/{repo}/actions/runs/{run_id}",
            headers=headers,
            timeout=30,
        )
        if response.status_code == 404:
            return None
        response.raise_for_status()
        body = response.json()
        return body if isinstance(body, dict) else None
    response = client.get(
        f"https://api.github.com/repos/{owner}/{repo}/actions/workflows/{workflow_file}/runs"
        "?event=workflow_dispatch&per_page=10",
        headers=headers,
        timeout=30,
    )
    response.raise_for_status()
    runs = response.json().get("workflow_runs") or []
    if prefer_run_id is not None:
        for item in runs:
            if item.get("id") == prefer_run_id:
                return item
    for item in runs:
        created = parse_gh_timestamp(item.get("created_at"))
        if created is None or created >= dispatched_at:
            return item
    return None


def wait_for_workflow_run(
    client: httpx.Client,
    *,
    owner: str,
    repo: str,
    workflow_file: str,
    commit: str,
    dispatched_at: datetime,
    gh_token: str,
    timeout_secs: int,
    poll_interval: float,
    log: Callable[[str], None],
    sleep_fn: Callable[[float], None],
    clock_fn: Callable[[], float],
) -> None:
    """Bounded synchronous CLI wait for the run dispatched at ``dispatched_at``."""
    deadline = clock_fn() + timeout_secs
    run_id: int | None = None
    last_status = "queued"
    while clock_fn() < deadline:
        candidate = find_workflow_run_once(
            client, owner=owner, repo=repo, workflow_file=workflow_file,
            gh_token=gh_token, dispatched_at=dispatched_at, run_id=None, prefer_run_id=run_id,
        )
        if run_id is not None and candidate is not None and candidate.get("id") != run_id:
            candidate = None
        if candidate is not None:
            run_id = candidate.get("id") or run_id
            status_val = str(candidate.get("status") or "")
            if status_val != last_status:
                last_status = status_val
                log(f"   {workflow_file} run #{candidate.get('id')}: {status_val}")
            if status_val == "completed":
                conclusion = candidate.get("conclusion")
                url = candidate.get("html_url") or (
                    f"https://api.github.com/repos/{owner}/{repo}/actions/workflows/{workflow_file}"
                )
                if conclusion != "success":
                    raise RuntimeError(f"GitHub Actions workflow '{workflow_file}' failed ({conclusion}): {url}")
                return
        sleep_fn(poll_interval)

    raise TimeoutError(f"Timed out after {timeout_secs}s waiting for {workflow_file} run for {commit[:7]}.")
