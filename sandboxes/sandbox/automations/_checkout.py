"""Host-side checkout reconstruction for explicit Automation Run Restart."""
from __future__ import annotations

from pathlib import Path

from ._bundle import BundleError, COMMIT_RE


def rebuild_checkout(github, task, destination, *, base_commit, branch, artifact=None):
    """Clone the base plus the validated committed-only bundle, keeping the same branch."""
    if not isinstance(base_commit, str) or not COMMIT_RE.fullmatch(base_commit):
        raise BundleError("Automation restart failed: the recorded base commit is unavailable")
    repo, default_branch = github._repo(task)
    token = github._token()
    dest = Path(destination).resolve()
    if dest.is_symlink():
        raise ValueError("Restart checkout destination is unsafe")
    dest.mkdir(parents=True, exist_ok=True)
    if any(dest.iterdir()):
        raise ValueError("Restart checkout destination must be empty")
    remote = f"https://github.com/{repo}.git"
    git = github._git_run
    git(
        ["git", "-c", "core.hooksPath=/dev/null", "clone", "--no-checkout", "--", remote, str(dest)],
        token=token,
    )
    try:
        git(["git", "-C", str(dest), "cat-file", "-e", f"{base_commit}^{{commit}}"], token=token)
    except RuntimeError:
        selected = (task.branch or default_branch).strip()
        git(
            ["git", "-C", str(dest), "-c", "core.hooksPath=/dev/null", "fetch", "--quiet", "--no-tags", "origin", selected],
            token=token,
        )
        git(["git", "-C", str(dest), "cat-file", "-e", f"{base_commit}^{{commit}}"], token=token)
    head, source = base_commit, "base"
    if artifact is not None:
        git(
            [
                "git", "-C", str(dest), "-c", "core.hooksPath=/dev/null",
                "fetch", "--quiet", "--no-tags", str(Path(artifact.path).resolve()), "HEAD",
            ],
            token=token,
        )
        candidate = git(["git", "-C", str(dest), "rev-parse", "FETCH_HEAD^{commit}"], token=token)
        if candidate != artifact.head_commit:
            raise BundleError("Automation bundle HEAD does not match this publication")
        git(
            ["git", "-C", str(dest), "merge-base", "--is-ancestor", base_commit, candidate],
            token=token,
        )
        head, source = candidate, "bundle"
    git(
        ["git", "-C", str(dest), "-c", "core.hooksPath=/dev/null", "checkout", "--quiet", "-B", branch, head],
        token=token,
    )
    verified = git(
        ["git", "-C", str(dest), "rev-parse", "HEAD^{commit}"], token=token
    )
    if verified != head:
        raise BundleError("Restarted checkout does not match the preserved head commit")
    return verified, source
