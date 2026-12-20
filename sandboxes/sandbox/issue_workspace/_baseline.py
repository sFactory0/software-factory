"""Resolve, cache, and check out the latest remote main for issue verification."""

from __future__ import annotations

import os
import re
import subprocess
import tempfile
from collections.abc import Callable
from pathlib import Path

from ._locks import KeyedLocks
from ._models import PreparationError, VerificationBaseline

_SAFE_REPO = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
_SHA = re.compile(r"[0-9a-f]{40,64}")
_RESOLVE_LOCKS = KeyedLocks()


def _resolve_lock(path: Path):
    """Serialize one cache path; the entry disappears when no caller holds it."""
    return _RESOLVE_LOCKS.hold(str(path))


def _safe_repo(repo: str) -> str:
    if not isinstance(repo, str) or not _SAFE_REPO.fullmatch(repo):
        raise PreparationError("The repository name is not safe for a Git checkout")
    return repo


class GitBaseline:
    """A durable bare cache plus an isolated checkout at the fetched main commit.

    The remote ``refs/heads/main`` is the only branch this adapter reads. A cache
    is cloned once and fetched on later preparations; every session receives its
    own checkout so one verification cannot move another session's baseline.
    """

    def __init__(
        self,
        root_dir: str | Path,
        *,
        git_runner: Callable[..., subprocess.CompletedProcess] = subprocess.run,
        remote_resolver: Callable[[str], str] | None = None,
        token_resolver: Callable[[], str | None] | None = None,
        timeout: int = 120,
    ):
        self.root_dir = Path(root_dir).resolve()
        self.git = git_runner
        self.remote_resolver = remote_resolver or (
            lambda repo: f"https://github.com/{repo}.git"
        )
        self.token_resolver = token_resolver
        self.timeout = timeout

    def resolve(self, repo: str) -> str:
        """Fetch the cache and return the latest remote main commit without a checkout.

        Reviewed actions call this immediately before dispatch so a moved main is
        detected instead of silently applying work to a newer codebase.
        """
        repo = _safe_repo(repo)
        remote = self.remote_resolver(repo)
        cache = self._cache(repo)
        token = self._token()
        with _resolve_lock(cache):
            with tempfile.TemporaryDirectory(prefix="factory-baseline-") as home:
                env = self._env(Path(home), token)
                try:
                    self._update_cache(cache, remote, env)
                    return self._main_commit(cache, env)
                except PreparationError:
                    raise
                except (OSError, subprocess.SubprocessError):
                    raise PreparationError(
                        "The latest remote main commit could not be resolved"
                    ) from None

    def prepare(self, repo: str, destination: str | Path) -> VerificationBaseline:
        repo = _safe_repo(repo)
        dest = Path(destination)
        if dest.is_symlink():
            raise PreparationError("The verification checkout path is unsafe")
        dest.mkdir(parents=True, exist_ok=True, mode=0o700)
        if any(dest.iterdir()):
            raise PreparationError(
                "The verification checkout destination must be empty"
            )
        remote = self.remote_resolver(repo)
        cache = self._cache(repo)
        token = self._token()
        with tempfile.TemporaryDirectory(prefix="factory-baseline-") as home:
            env = self._env(Path(home), token)
            try:
                self._update_cache(cache, remote, env)
                commit = self._main_commit(cache, env)
                self._checkout(cache, dest, commit, env)
            except PreparationError:
                raise
            except (OSError, subprocess.SubprocessError):
                raise PreparationError(
                    "The latest remote main commit could not be resolved or checked out"
                ) from None
        if not _SHA.fullmatch(commit):
            raise PreparationError("The remote main branch did not resolve to a commit")
        return VerificationBaseline(
            ref="refs/heads/main",
            commit=commit,
            verified_at=_now_iso(),
        )

    def can_restore(self, repo: str, commit: str) -> bool:
        """Whether the host baseline cache can rebuild exactly this recorded commit."""
        if not isinstance(commit, str) or not _SHA.fullmatch(commit):
            return False
        try:
            repo = _safe_repo(repo)
        except PreparationError:
            return False
        owner, name = repo.split("/", 1)
        cache = self.root_dir / "issue-workspace" / "repositories" / owner / f"{name}.git"
        if cache.is_symlink() or not cache.is_dir():
            return False
        with tempfile.TemporaryDirectory(prefix="factory-baseline-check-") as home:
            env = self._env(Path(home), None)
            try:
                self._run(["cat-file", "-e", f"{commit}^{{commit}}"], env, cwd=cache)
            except PreparationError:
                return False
        return True

    def restore(self, repo: str, destination: str | Path, commit: str) -> VerificationBaseline:
        """Recreate one checkout at the exact recorded baseline commit from the host cache."""
        repo = _safe_repo(repo)
        if not self.can_restore(repo, commit):
            raise PreparationError(
                "The recorded main baseline cannot be rebuilt from host artifacts"
            )
        dest = Path(destination)
        if dest.is_symlink():
            raise PreparationError("The verification checkout path is unsafe")
        dest.mkdir(parents=True, exist_ok=True, mode=0o700)
        if any(dest.iterdir()):
            raise PreparationError("The verification checkout destination must be empty")
        owner, name = repo.split("/", 1)
        cache = self.root_dir / "issue-workspace" / "repositories" / owner / f"{name}.git"
        with tempfile.TemporaryDirectory(prefix="factory-baseline-") as home:
            env = self._env(Path(home), None)
            try:
                self._checkout(cache, dest, commit, env)
            except (OSError, subprocess.SubprocessError, PreparationError):
                raise PreparationError(
                    "The recorded main baseline could not be checked out from host artifacts"
                ) from None
        return VerificationBaseline(
            ref="refs/heads/main", commit=commit, verified_at=_now_iso()
        )

    def _cache(self, repo: str) -> Path:
        owner, name = repo.split("/", 1)
        root = self.root_dir / "issue-workspace" / "repositories"
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        for directory in (root / owner,):
            if directory.is_symlink():
                raise PreparationError("The verification repository cache is unsafe")
            directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        cache = root / owner / f"{name}.git"
        if cache.is_symlink():
            raise PreparationError("The verification repository cache is unsafe")
        return cache

    def _token(self) -> str | None:
        if self.token_resolver is None:
            return None
        try:
            token = self.token_resolver()
        except Exception:
            raise PreparationError(
                "The saved Factory Host GitHub connection is unavailable"
            ) from None
        return token.strip() if token and token.strip() else None

    @staticmethod
    def _env(home: Path, token: str | None) -> dict[str, str]:
        env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": str(home),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_TRACE": "0",
            "GIT_TRACE_CURL": "0",
        }
        if token:
            askpass = home / "askpass"
            askpass.write_text(
                "#!/bin/sh\n"
                "case \"$1\" in *Username*) printf '%s\\n' x-access-token;; "
                "*) printf '%s\\n' \"$GIT_TOKEN\";; esac\n",
                encoding="utf-8",
            )
            askpass.chmod(0o700)
            env.update({"GIT_ASKPASS": str(askpass), "GIT_TOKEN": token})
        return env

    def _run(
        self, args: list[str], env: dict[str, str], cwd: Path | None = None
    ) -> str:
        result = self.git(
            ["git", "-c", "core.hooksPath=/dev/null", *args],
            cwd=str(cwd) if cwd else None,
            env=env,
            capture_output=True,
            text=True,
            timeout=self.timeout,
            check=False,
        )
        if result.returncode:
            raise PreparationError(self._failure(args))
        return (result.stdout or "").strip()

    @staticmethod
    def _failure(args: list[str]) -> str:
        joined = " ".join(args)
        if "main" in joined:
            return "The repository has no resolvable remote main branch"
        return "The repository checkout could not be prepared"

    def _update_cache(self, cache: Path, remote: str, env: dict[str, str]) -> None:
        if not cache.exists():
            self._run(["clone", "--bare", "--quiet", remote, str(cache)], env)
            return
        if not (cache / "config").is_file():
            raise PreparationError("The saved verification repository cache is invalid")
        remotes = self._run(["remote"], env, cwd=cache).splitlines()
        if "origin" not in remotes:
            self._run(["remote", "add", "origin", remote], env, cwd=cache)
        self._run(
            [
                "fetch",
                "--quiet",
                "--force",
                "--prune",
                "origin",
                "+refs/heads/main:refs/heads/main",
            ],
            env,
            cwd=cache,
        )

    def _main_commit(self, cache: Path, env: dict[str, str]) -> str:
        try:
            commit = self._run(
                ["rev-parse", "--verify", "refs/heads/main^{commit}"],
                env,
                cwd=cache,
            )
        except PreparationError:
            raise PreparationError(
                "The repository has no resolvable remote main branch"
            ) from None
        if not _SHA.fullmatch(commit):
            raise PreparationError(
                "The repository has no resolvable remote main branch"
            )
        return commit

    def _checkout(
        self, cache: Path, destination: Path, commit: str, env: dict[str, str]
    ) -> None:
        self._run(["init", "--quiet", str(destination)], env)
        self._run(
            ["fetch", "--quiet", str(cache), "refs/heads/main"],
            env,
            cwd=destination,
        )
        self._run(["checkout", "--quiet", "--detach", commit], env, cwd=destination)
        head = self._run(["rev-parse", "HEAD"], env, cwd=destination)
        if head != commit:
            raise PreparationError("The verification checkout does not match main")


def _now_iso() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()
