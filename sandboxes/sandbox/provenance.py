"""Host Git identity and software-factory repository provenance resolution."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import re
import subprocess
from typing import Callable


FACTORY_REPOSITORY_NAME = "software-factory"
_COMMIT_RE = re.compile(r"[0-9a-f]{4,40}")


def normalize_repository_identity(value: str | None) -> str | None:
    """Return a case-folded ``owner/name`` identity, or ``None`` when the value is not fully qualified."""
    text = (value or "").strip().strip("/")
    if text.count("/") != 1:
        return None
    owner, name = text.split("/", 1)
    if not owner or not name or "/" in name:
        return None
    return f"{owner.casefold()}/{name.casefold()}"


def qualify_repository(owner: str | None, name: str | None) -> str | None:
    """Build a fully qualified repository identity; a missing owner or name fails closed."""
    return normalize_repository_identity(f"{owner or ''}/{name or ''}")


def is_factory_repository(
    target_repository: str | None, factory_repository: str | None = None
) -> bool:
    """Whether a target is exactly the configured Factory repository, never only the same bare name."""
    target = normalize_repository_identity(target_repository)
    factory = normalize_repository_identity(factory_repository) or factory_repository_identity()
    return bool(target and factory and target == factory)


def factory_repository_identity(owner: str | None = None) -> str | None:
    """The configured Factory repository identity; no owner means no Factory privileges."""
    configured = (owner or os.environ.get("GH_ORG_NAME") or os.environ.get("GH_ORG") or "").strip()
    return qualify_repository(configured, FACTORY_REPOSITORY_NAME)


def normalize_factory_commit(value: object) -> str | None:
    """Returns a lowercase 4-40 character commit hash, or None for missing or non-hash metadata."""
    if not isinstance(value, str):
        return None
    clean = value.strip().lower()
    return clean if _COMMIT_RE.fullmatch(clean) else None


def resolve_launch_creation_provenance(
    host_resolve: Callable[[Path | None], dict[str, str]],
    repo_root: Path | None,
    *,
    from_snapshot: str | None,
) -> dict[str, str]:
    """Resolves the Factory creation provenance for a fresh launch or a snapshot restore.

    A snapshot restore inherits the snapshot's recorded creation commit instead of the host's
    current revision. A legacy snapshot with no recorded commit stays unknown.
    """
    provenance = dict(host_resolve(repo_root))
    if not from_snapshot:
        return provenance
    from sandbox.snapshot_provenance import snapshot_creation_provenance

    commit, dirty = snapshot_creation_provenance(from_snapshot)
    if not commit:
        return {
            **provenance,
            "SOFTWARE_FACTORY_COMMIT": "unknown",
            "SOFTWARE_FACTORY_COMMIT_SHORT": "unknown",
            "SOFTWARE_FACTORY_REF": "unknown",
            "SOFTWARE_FACTORY_DIRTY": "0",
        }
    return {
        **provenance,
        "SOFTWARE_FACTORY_COMMIT": commit,
        "SOFTWARE_FACTORY_COMMIT_SHORT": commit[:7],
        "SOFTWARE_FACTORY_REF": "unknown",
        "SOFTWARE_FACTORY_DIRTY": dirty or "0",
    }


@dataclass(frozen=True)
class LaunchRepository:
    """A launch target after the Factory organization and matching testing rule are applied."""

    full_name: str
    owner: str
    name: str
    testing_baseline: bool


def resolve_launch_repository(
    raw: str | None,
    *,
    default_org: str | None,
    testing: bool = False,
    on_factory_host: bool = False,
) -> LaunchRepository | None:
    """Resolve a launch repository to ``owner/name``, applying the ``test-`` prefix once.

    A bare name belongs to ``default_org``. A testing launch of the Factory repository keeps its
    name and lets the app name carry the prefix, matching the Modal launcher's long-standing rule.
    """
    cleaned = (raw or "").strip().rstrip("/")
    if not cleaned:
        return None
    if "/" in cleaned:
        owner, name = cleaned.split("/", 1)
        owner, name = owner.strip(), name.strip()
    else:
        org = (default_org or "").strip()
        if not org:
            if on_factory_host:
                raise ValueError(
                    f"Target repository '{cleaned}' has no owner prefix and no GitHub organization is connected. "
                    f"Specify owner/repo (e.g. owner/{cleaned}) or connect a GitHub Organization in "
                    "Factory Settings → Connections."
                )
            raise ValueError(
                f"Target repository '{cleaned}' has no owner prefix and GH_ORG_NAME is not set. "
                f"Specify owner/repo (e.g. owner/{cleaned}) or set the GitHub organization in Factory Settings."
            )
        owner, name = org, cleaned
    testing_baseline = testing and (owner.casefold(), name.casefold()) == (
        (default_org or "").strip().casefold(), FACTORY_REPOSITORY_NAME.casefold(),
    )
    if testing and not testing_baseline and not name.startswith("test-"):
        name = f"test-{name}"
    return LaunchRepository(
        full_name=f"{owner}/{name}", owner=owner, name=name, testing_baseline=testing_baseline
    )


def resolve_host_git_identity(repo_root: Path | None = None) -> dict[str, str]:
    """Dynamically resolves host Git identity from environment, .env file, or git configuration."""
    git_env: dict[str, str] = {}
    name = (
        os.environ.get("GIT_AUTHOR_NAME")
        or os.environ.get("GIT_COMMITTER_NAME")
        or os.environ.get("DEFAULT_GIT_NAME")
    )
    email = (
        os.environ.get("GIT_AUTHOR_EMAIL")
        or os.environ.get("GIT_COMMITTER_EMAIL")
        or os.environ.get("DEFAULT_GIT_EMAIL")
    )

    if not name or not email:
        if repo_root:
            dotenv_paths = [repo_root / ".env"]
        else:
            dotenv_paths = [Path("/root/.env"), Path.cwd() / ".env"], Path(__file__).resolve().parent.parent / ".env"
        for p in dotenv_paths:
            if isinstance(p, Path) and p.is_file():
                try:
                    for line in p.read_text(encoding="utf-8").splitlines():
                        line = line.strip()
                        if line.startswith("#") or "=" not in line:
                            continue
                        k, v = line.split("=", 1)
                        k, v = k.strip(), v.strip().strip("'\"")
                        if not name and k in ("DEFAULT_GIT_NAME", "GIT_AUTHOR_NAME"):
                            name = v
                        if not email and k in ("DEFAULT_GIT_EMAIL", "GIT_AUTHOR_EMAIL"):
                            email = v
                except Exception:
                    pass
                if name and email:
                    break

    if not name:
        try:
            res = subprocess.run(
                ["git", "config", "user.name"],
                capture_output=True,
                text=True,
                check=False,
            )
            if res.returncode == 0 and res.stdout.strip():
                name = res.stdout.strip()
        except Exception:
            pass
    if not email:
        try:
            res = subprocess.run(
                ["git", "config", "user.email"],
                capture_output=True,
                text=True,
                check=False,
            )
            if res.returncode == 0 and res.stdout.strip():
                email = res.stdout.strip()
        except Exception:
            pass

    if name:
        git_env["GIT_AUTHOR_NAME"] = name
        git_env["GIT_COMMITTER_NAME"] = name
        git_env["DEFAULT_GIT_NAME"] = name
    if email:
        git_env["GIT_AUTHOR_EMAIL"] = email
        git_env["GIT_COMMITTER_EMAIL"] = email
        git_env["DEFAULT_GIT_EMAIL"] = email
    return git_env


def resolve_host_software_factory_provenance(repo_root: Path | None = None) -> dict[str, str]:
    """Dynamically resolves software-factory Git provenance and dirty state.

    Hierarchy:
    1. If SOFTWARE_FACTORY_FORCE_ENV == "1", explicitly respect process environment variables.
    2. If target directory contains a valid Git repository ((target_dir / ".git").exists()),
       inspect Git directly (git rev-parse HEAD, git symbolic-ref, git status --porcelain).
    3. Fall back to process environment variables (e.g. inside deployed Modal cloud containers).
    4. Fall back to "unknown" sentinels if neither Git nor environment variables are available.
    """
    target_dir = repo_root or (
        Path(__file__).resolve().parents[2]
        if (Path(__file__).resolve().parents[2] / ".git").exists()
        else Path(__file__).resolve().parent.parent
    )
    force_env = os.environ.get("SOFTWARE_FACTORY_FORCE_ENV") == "1"

    commit = ""
    commit_short = ""
    ref = ""
    dirty = ""

    # 1. Explicit force environment override (for CI or mocked fixtures)
    if force_env:
        commit = os.environ.get("SOFTWARE_FACTORY_COMMIT", "").strip()
        commit_short = os.environ.get("SOFTWARE_FACTORY_COMMIT_SHORT", "").strip()
        ref = os.environ.get("SOFTWARE_FACTORY_REF", "").strip()
        dirty = os.environ.get("SOFTWARE_FACTORY_DIRTY", "").strip()
        if commit == "unknown":
            commit = ""
        if commit_short == "unknown":
            commit_short = ""
        if ref == "unknown":
            ref = ""

    # 2. Live Git inspection when a .git repository/worktree exists
    if not force_env and (target_dir / ".git").exists():
        try:
            res = subprocess.run(
                ["git", "rev-parse", "HEAD"],
                cwd=target_dir,
                capture_output=True,
                text=True,
                check=False,
            )
            if res.returncode == 0 and res.stdout.strip():
                commit = res.stdout.strip()

            res_short = subprocess.run(
                ["git", "rev-parse", "--short", "HEAD"],
                cwd=target_dir,
                capture_output=True,
                text=True,
                check=False,
            )
            if res_short.returncode == 0 and res_short.stdout.strip():
                commit_short = res_short.stdout.strip()
            elif commit and len(commit) >= 7:
                commit_short = commit[:7]

            res_ref = subprocess.run(
                ["git", "symbolic-ref", "--short", "HEAD"],
                cwd=target_dir,
                capture_output=True,
                text=True,
                check=False,
            )
            if res_ref.returncode == 0 and res_ref.stdout.strip():
                ref = res_ref.stdout.strip()
            else:
                res_ref2 = subprocess.run(
                    ["git", "rev-parse", "--abbrev-ref", "HEAD"],
                    cwd=target_dir,
                    capture_output=True,
                    text=True,
                    check=False,
                )
                if res_ref2.returncode == 0 and res_ref2.stdout.strip():
                    ref = res_ref2.stdout.strip()

            res_status = subprocess.run(
                ["git", "status", "--porcelain"],
                cwd=target_dir,
                capture_output=True,
                text=True,
                check=False,
            )
            if res_status.returncode == 0:
                dirty = "1" if res_status.stdout.strip() else "0"
        except Exception:
            pass

    # 3. Fallback to process environment variables (cloud container or missing .git)
    if not commit:
        env_commit = os.environ.get("SOFTWARE_FACTORY_COMMIT", "").strip()
        if env_commit and env_commit != "unknown":
            commit = env_commit
    if not commit_short:
        env_short = os.environ.get("SOFTWARE_FACTORY_COMMIT_SHORT", "").strip()
        if env_short and env_short != "unknown":
            commit_short = env_short
        elif commit and commit != "unknown" and len(commit) >= 7:
            commit_short = commit[:7]
    if not ref:
        env_ref = os.environ.get("SOFTWARE_FACTORY_REF", "").strip()
        if env_ref and env_ref != "unknown":
            ref = env_ref
    if not dirty:
        env_dirty = os.environ.get("SOFTWARE_FACTORY_DIRTY", "").strip()
        if env_dirty:
            dirty = env_dirty

    return {
        "SOFTWARE_FACTORY_COMMIT": commit or "unknown",
        "SOFTWARE_FACTORY_COMMIT_SHORT": commit_short or (commit[:7] if commit and commit != "unknown" else "unknown"),
        "SOFTWARE_FACTORY_REF": ref or "unknown",
        "SOFTWARE_FACTORY_DIRTY": dirty or "0",
    }
