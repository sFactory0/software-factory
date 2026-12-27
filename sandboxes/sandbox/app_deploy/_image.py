"""Resolve the commit-pinned Hosted App image and wait for its Actions build."""

from __future__ import annotations

from collections.abc import Callable
import time
import urllib.parse

from sandbox.github import GitHubClient

WORKFLOW_PATH = ".github/workflows/factory-image.yml"
WAIT_SECONDS = 15 * 60


def _api(token: str, path: str) -> dict:
    response = GitHubClient(token, user_agent="software-factory-hosted-app-deploy").request("GET", path)
    return response.json()


def _resolve_commit(owner: str, repo: str, branch: str, token: str) -> str:
    owner_q, repo_q, branch_q = map(lambda value: urllib.parse.quote(value, safe=""), (owner, repo, branch))
    data = _api(token, f"/repos/{owner_q}/{repo_q}/commits/{branch_q}")
    sha = data.get("sha")
    if not isinstance(sha, str) or len(sha) != 40:
        raise RuntimeError(f"GitHub did not return a full commit SHA for {owner}/{repo}@{branch}.")
    return sha.lower()


def _workflow_run(owner: str, repo: str, sha: str, token: str) -> dict | None:
    owner_q, repo_q = (urllib.parse.quote(value, safe="") for value in (owner, repo))
    data = _api(token, f"/repos/{owner_q}/{repo_q}/actions/runs?head_sha={sha}&per_page=100")
    for run in data.get("workflow_runs", []):
        if run.get("path") == WORKFLOW_PATH:
            return run
    return None


def _image_exists(owner: str, repo: str, sha: str, token: str) -> bool:
    owner_q, repo_q = (urllib.parse.quote(value.lower(), safe="") for value in (owner, repo))
    client = GitHubClient(token, user_agent="software-factory-hosted-app-deploy")
    response = client.send("GET", f"/orgs/{owner_q}/packages/container/{repo_q}/versions?per_page=100")
    if response.status == 404:
        response = client.send("GET", f"/users/{owner_q}/packages/container/{repo_q}/versions?per_page=100")
    if response.status == 404:
        return False
    if response.status != 200:
        raise RuntimeError(f"Cannot inspect GHCR package versions for {owner}/{repo} (HTTP {response.status}).")
    data = response.json()
    return any(sha in (version.get("metadata", {}).get("container", {}).get("tags") or []) for version in data)


def resolve_hosted_image(
    owner: str,
    repo: str,
    branch: str,
    token: str,
    *,
    commit: str | None = None,
    timeout_secs: int = WAIT_SECONDS,
    poll_interval: float = 10,
    registry_token: str | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
    log: Callable[[str], None] = print,
) -> tuple[str, str]:
    """Returns the GHCR reference and SHA after the workflow succeeds and package tag appears.

    With `commit`, the image for exactly that commit is used instead of resolving the branch head again, so a
    branch that moves during verification cannot change what is deployed.
    """
    sha = commit.lower() if commit else _resolve_commit(owner, repo, branch, token)
    image = f"ghcr.io/{owner.lower()}/{repo.lower()}:{sha}"
    # An image that exists is the answer, whatever the run says: only the workflow pushes this tag, and a later
    # step of the run (the retention cleanup) may fail after the push.
    if _image_exists(owner, repo, sha, registry_token or token):
        log(f"✓ Hosted App image is ready: {image}")
        return image, sha
    run = _workflow_run(owner, repo, sha, token)
    if run is None:
        raise RuntimeError(
            f"No Hosted App image workflow run exists for {owner}/{repo}@{sha[:7]}. "
            "Add the project-owned .github/workflows/factory-image.yml workflow, or use --build-on-host."
        )
    url = run.get("html_url") or f"https://github.com/{owner}/{repo}/actions"
    _check_workflow_outcome(run, url)

    deadline = time.monotonic() + timeout_secs
    while True:
        if _image_exists(owner, repo, sha, registry_token or token):
            log(f"✓ Hosted App image is ready: {image}")
            return image, sha
        run = _workflow_run(owner, repo, sha, token)
        if run:
            _check_workflow_outcome(run, run.get("html_url") or url)
        if time.monotonic() >= deadline:
            raise TimeoutError(f"Timed out after {timeout_secs}s waiting for Hosted App image {image}; CI: {url}")
        log(f"Waiting for Hosted App image {image}...")
        sleep_fn(min(poll_interval, max(0, deadline - time.monotonic())))


def _check_workflow_outcome(run: dict, url: str) -> None:
    """Stops on a failed build and explains skipped jobs on non-default branches."""
    if run.get("status") != "completed":
        return
    conclusion = run.get("conclusion")
    if conclusion == "skipped":
        raise RuntimeError(
            "The Hosted App image job was skipped because it only builds the default branch. "
            "Use a default-branch commit or --build-on-host."
        )
    if conclusion != "success":
        raise RuntimeError(f"Hosted App CI image build failed: {url}")
