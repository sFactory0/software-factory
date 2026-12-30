"""Central Config Store persistence: GitHub contents, versions and failure semantics."""

from __future__ import annotations

import base64
import binascii
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any, Callable
import urllib.parse

from sandbox.github import GitHubClient, GitHubError

DEFAULT_CONFIG_REPO = "config"
GITHUB_TIMEOUT_SECONDS = 20


class ConfigStoreError(GitHubError):
    """A failed repository operation; absence is represented separately."""


class ConfigStoreStaleError(ConfigStoreError):
    """The repository ref moved since the version the caller read; nothing was committed."""


class ConfigStoreHTTPError(ConfigStoreError):
    def __init__(self, status: int, body: Any, location: str):
        self.status = status
        self.body = body
        message = (
            body.get("message", f"HTTP {status}")
            if isinstance(body, dict)
            else str(body)
        )
        super().__init__(
            f"Central Config Store operation failed for '{location}' (HTTP {status}): {message}",
            status=status,
            kind="http",
        )

    @property
    def creation_collision(self) -> bool:
        message = str(self.body).lower()
        return self.status == 409 or (
            self.status == 422
            and (
                "already exists" in message
                or ("sha" in message and "supplied" in message)
            )
        )


def github_json_request(
    url: str, token: str, *, method: str = "GET", payload: dict | None = None
) -> tuple[int, Any]:
    """HTTP adapter. Every request is authenticated, bounded, fresh and never redirect-following."""
    client = GitHubClient(
        token,
        user_agent="software-factory-config-store",
        timeout=GITHUB_TIMEOUT_SECONDS,
        extra_headers={"Cache-Control": "no-cache, max-age=0", "Pragma": "no-cache"},
    )
    try:
        response = client.send(method, url, json=payload)
    except GitHubError as error:
        raise ConfigStoreError(
            f"Central Config Store request failed: {error.kind}"
        ) from None
    try:
        body = response.json() if response.body else {}
    except (ValueError, UnicodeDecodeError) as error:
        if response.status >= 400:
            return response.status, {"message": response.text()[:500]}
        raise ConfigStoreError(
            f"Central Config Store request failed: {type(error).__name__}"
        ) from None
    return response.status, body


@dataclass(frozen=True)
class StoredFile:
    path: str
    content: bytes
    sha: str
    html_url: str | None = None


@dataclass(frozen=True)
class StoredCommit:
    path: str
    sha: str
    commit_sha: str
    html_url: str | None = None
    size: int = 0


@dataclass(frozen=True)
class StoredBatchCommit:
    branch: str
    commit_sha: str
    tree_sha: str
    changed: tuple[str, ...]


class CentralConfigStore:
    """Repository-scoped persistence with explicit create/update/delete preconditions.

    The injected request adapter is the sole external seam. Domain modules keep
    plaintext/encryption, naming and filtering policies. Writes are never retried
    automatically: a stale SHA or ambiguous network failure requires caller intent.
    """

    def __init__(
        self,
        owner: str,
        token: str,
        repo: str = DEFAULT_CONFIG_REPO,
        *,
        request: Callable | None = None,
    ):
        self.owner, self.repo, self.token = owner, repo, token
        self._request = request or github_json_request
        self._base = f"https://api.github.com/repos/{urllib.parse.quote(owner, safe='')}/{urllib.parse.quote(repo, safe='')}"

    @staticmethod
    def _validated_path(path: str) -> str:
        if path and (
            PurePosixPath(path).is_absolute()
            or "\\" in path
            or "\0" in path
            or any(part in ("", ".", "..") for part in path.split("/"))
        ):
            raise ValueError(f"Invalid Central Config Store path: {path!r}")
        return path

    def _contents_url(self, path: str) -> str:
        self._validated_path(path)
        return f"{self._base}/contents/{urllib.parse.quote(path, safe='/')}"

    def _git_url(self, suffix: str) -> str:
        return f"{self._base}/git/{suffix}"

    @staticmethod
    def _quote_ref(value: str) -> str:
        return urllib.parse.quote(value, safe="/")

    def _call(
        self,
        url: str,
        *,
        method: str = "GET",
        payload: dict | None = None,
        accepted=(200,),
    ):
        status, body = self._request(url, self.token, method=method, payload=payload)
        if status not in accepted:
            raise ConfigStoreHTTPError(
                status, body, url.removeprefix("https://api.github.com/repos/")
            )
        return status, body

    def _file_metadata(self, path: str) -> dict | None:
        status, body = self._call(self._contents_url(path), accepted=(200, 404))
        if status == 404:
            return None
        if not isinstance(body, dict):
            raise ConfigStoreError(f"Expected file metadata for '{path}'")
        return body

    def read(self, path: str) -> StoredFile | None:
        body = self._file_metadata(path)
        if body is None:
            return None
        if body.get("encoding", "base64") != "base64" or not isinstance(
            body.get("content"), str
        ):
            raise ConfigStoreError(f"Expected base64 file content for '{path}'")
        try:
            # GitHub wraps base64 in newlines; reject invalid content rather than
            # silently decoding garbage into an empty or incomplete secret file.
            encoded = "".join(body["content"].split()).encode("ascii")
            content = base64.b64decode(encoded, validate=True)
        except (ValueError, binascii.Error) as error:
            raise ConfigStoreError(
                f"Malformed base64 file content for '{path}'"
            ) from error
        return StoredFile(
            str(body.get("path") or path),
            content,
            str(body.get("sha") or ""),
            body.get("html_url"),
        )

    def list_directory(self, path: str) -> list[dict]:
        status, body = self._call(self._contents_url(path), accepted=(200, 404))
        if status == 404:
            return []
        if not isinstance(body, list) or not all(
            isinstance(item, dict) for item in body
        ):
            raise ConfigStoreError(f"Expected directory entries for '{path}'")
        return body

    def list_tree(self) -> list[dict]:
        status, body = self._call(
            f"{self._base}/git/trees/HEAD?recursive=1", accepted=(200, 404, 409)
        )
        if status == 404 or (
            status == 409
            and isinstance(body, dict)
            and "empty" in str(body.get("message", "")).lower()
        ):
            return []
        if status == 409:
            raise ConfigStoreHTTPError(status, body, self._base)
        if (
            not isinstance(body, dict)
            or not isinstance(body.get("tree"), list)
            or body.get("truncated")
            or not all(isinstance(entry, dict) for entry in body["tree"])
        ):
            raise ConfigStoreError(
                "Central Config Store tree was malformed or incomplete"
            )
        return body["tree"]

    def default_branch(self) -> str:
        _, body = self._call(self._base)
        branch = body.get("default_branch") if isinstance(body, dict) else None
        if not isinstance(branch, str) or not branch.strip():
            raise ConfigStoreError("Central Config Store repository metadata has no default branch")
        return branch.strip()

    def head(self, branch: str | None = None) -> tuple[str, str, str]:
        """Return `(branch, head commit SHA, root tree SHA)` for one exact branch ref."""
        branch = branch or self.default_branch()
        _, body = self._call(
            self._git_url(f"ref/heads/{self._quote_ref(branch)}")
        )
        target = body.get("object") if isinstance(body, dict) else None
        sha = target.get("sha") if isinstance(target, dict) else None
        if not isinstance(sha, str) or not sha:
            raise ConfigStoreError(f"Malformed ref for branch '{branch}'")
        _, commit = self._call(self._git_url(f"commits/{urllib.parse.quote(sha, safe='')}"))
        tree = commit.get("tree") if isinstance(commit, dict) else None
        tree_sha = tree.get("sha") if isinstance(tree, dict) else None
        if not isinstance(tree_sha, str) or not tree_sha:
            raise ConfigStoreError(f"Malformed commit metadata for '{sha}'")
        return branch, sha, tree_sha

    def tree(self, tree_sha: str, *, recursive: bool = True) -> list[dict]:
        if not tree_sha:
            raise ValueError("A tree SHA is required")
        suffix = f"trees/{urllib.parse.quote(tree_sha, safe='')}"
        if recursive:
            suffix += "?recursive=1"
        status, body = self._call(self._git_url(suffix), accepted=(200, 404, 409))
        if status == 404 or (
            status == 409
            and isinstance(body, dict)
            and "empty" in str(body.get("message", "")).lower()
        ):
            return []
        if status == 409:
            raise ConfigStoreHTTPError(status, body, self._base)
        if (
            not isinstance(body, dict)
            or not isinstance(body.get("tree"), list)
            or body.get("truncated")
            or not all(isinstance(entry, dict) for entry in body["tree"])
        ):
            raise ConfigStoreError(
                "Central Config Store tree was malformed or incomplete"
            )
        return body["tree"]

    def read_blob(self, sha: str) -> bytes:
        if not sha:
            raise ValueError("A blob SHA is required")
        _, body = self._call(self._git_url(f"blobs/{urllib.parse.quote(sha, safe='')}"))
        if (
            not isinstance(body, dict)
            or body.get("encoding") != "base64"
            or not isinstance(body.get("content"), str)
        ):
            raise ConfigStoreError(f"Expected base64 blob content for '{sha}'")
        try:
            encoded = "".join(body["content"].split()).encode("ascii")
            return base64.b64decode(encoded, validate=True)
        except (ValueError, binascii.Error) as error:
            raise ConfigStoreError(f"Malformed base64 blob content for '{sha}'") from error

    def _create_blob(self, content: bytes) -> str:
        _, body = self._call(
            self._git_url("blobs"),
            method="POST",
            payload={"content": base64.b64encode(content).decode("ascii"), "encoding": "base64"},
            accepted=(201,),
        )
        sha = body.get("sha") if isinstance(body, dict) else None
        if not isinstance(sha, str) or not sha:
            raise ConfigStoreError("Malformed blob creation response")
        return sha

    def commit_files(
        self,
        changes: Sequence[tuple[str, bytes | None]],
        message: str,
        *,
        expected_head_sha: str,
        branch: str | None = None,
    ) -> StoredBatchCommit:
        """Create one commit for every change (None deletes a path) at the expected branch head."""
        if not message.strip():
            raise ValueError("A commit message is required")
        if not changes:
            raise ValueError("At least one file change is required")
        if not expected_head_sha:
            raise ValueError("expected_head_sha is required")
        paths = []
        for path, _content in changes:
            self._validated_path(path)
            if not path:
                raise ValueError("A file path is required")
            if path in paths:
                raise ValueError(f"Duplicate changed path: {path!r}")
            paths.append(path)
        branch = branch or self.default_branch()
        branch, head_sha, tree_sha = self.head(branch)
        if head_sha != expected_head_sha:
            raise ConfigStoreStaleError(
                f"Central Config Store branch '{branch}' moved since the requested version"
            )
        entries = []
        for path, content in changes:
            if content is None:
                entries.append({"path": path, "mode": "100644", "type": "blob", "sha": None})
            else:
                blob_sha = self._create_blob(content)
                entries.append({"path": path, "mode": "100644", "type": "blob", "sha": blob_sha})
        _, tree_body = self._call(
            self._git_url("trees"),
            method="POST",
            payload={"base_tree": tree_sha, "tree": entries},
            accepted=(201,),
        )
        new_tree = tree_body.get("sha") if isinstance(tree_body, dict) else None
        if not isinstance(new_tree, str) or not new_tree:
            raise ConfigStoreError("Malformed tree creation response")
        _, commit_body = self._call(
            self._git_url("commits"),
            method="POST",
            payload={"message": message, "tree": new_tree, "parents": [head_sha]},
            accepted=(201,),
        )
        commit_sha = commit_body.get("sha") if isinstance(commit_body, dict) else None
        if not isinstance(commit_sha, str) or not commit_sha:
            raise ConfigStoreError("Malformed commit creation response")
        status, body = self._request(
            self._git_url(f"refs/heads/{self._quote_ref(branch)}"),
            self.token,
            method="PATCH",
            payload={"sha": commit_sha, "force": False},
        )
        if status in (409, 422):
            raise ConfigStoreStaleError(
                f"Central Config Store branch '{branch}' moved before the commit could be applied"
            )
        if status != 200:
            raise ConfigStoreHTTPError(
                status,
                body,
                self._git_url(f"refs/heads/{branch}").removeprefix("https://api.github.com/repos/"),
            )
        return StoredBatchCommit(branch, commit_sha, new_tree, tuple(paths))

    def write(
        self,
        path: str,
        content: bytes,
        message: str,
        *,
        expected_sha: str | None = None,
    ) -> StoredCommit:
        """None means create-only; an explicit SHA means conditional replacement."""
        if not path:
            raise ValueError("A file path is required")
        payload = {
            "message": message,
            "content": base64.b64encode(content).decode("ascii"),
        }
        if expected_sha is not None:
            payload["sha"] = expected_sha
        _, body = self._call(
            self._contents_url(path), method="PUT", payload=payload, accepted=(200, 201)
        )
        if not isinstance(body, dict):
            raise ConfigStoreError(f"Malformed commit response for '{path}'")
        file = body.get("content") or {}
        commit = body.get("commit") or {}
        if (
            not isinstance(file, dict)
            or not isinstance(commit, dict)
            or not (file.get("sha") or commit.get("sha"))
        ):
            raise ConfigStoreError(f"Malformed commit response for '{path}'")
        return StoredCommit(
            str(file.get("path") or path),
            str(file.get("sha") or ""),
            str(commit.get("sha") or ""),
            file.get("html_url"),
            int(file.get("size") or len(content)),
        )

    def upsert(self, path: str, content: bytes, message: str) -> StoredCommit:
        """Discover the current version once and conditionally write; conflicts propagate."""
        current = self._file_metadata(path)
        if current is not None and not current.get("sha"):
            raise ConfigStoreError(f"Missing file version for '{path}'")
        return self.write(
            path, content, message, expected_sha=current["sha"] if current else None
        )

    def delete(self, path: str, expected_sha: str, message: str) -> None:
        if not path or not expected_sha:
            raise ValueError("Deletion requires a file path and expected SHA")
        self._call(
            self._contents_url(path),
            method="DELETE",
            payload={"message": message, "sha": expected_sha},
        )

    def ensure_private_repository(self, *, create_if_missing: bool = False) -> None:
        status, _ = self._call(self._base, accepted=(200, 404))
        if status == 200:
            return
        if not create_if_missing:
            raise FileNotFoundError(
                f"Repository '{self.owner}/{self.repo}' does not exist yet."
            )
        _, owner = self._call(
            f"https://api.github.com/users/{urllib.parse.quote(self.owner, safe='')}"
        )
        if not isinstance(owner, dict):
            raise ConfigStoreError("Malformed GitHub owner metadata")
        url = (
            f"https://api.github.com/orgs/{urllib.parse.quote(self.owner, safe='')}/repos"
            if owner.get("type") == "Organization"
            else "https://api.github.com/user/repos"
        )
        self._call(
            url,
            method="POST",
            payload={
                "name": self.repo,
                "private": True,
                "auto_init": True,
                "description": "Private Central Config Store (caddy/) for Software Factory",
            },
            accepted=(200, 201),
        )
