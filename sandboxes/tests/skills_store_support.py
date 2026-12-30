"""In-memory GitHub Git Data API for Shared Agent Skill store tests."""

from __future__ import annotations

import base64
import json
from urllib.parse import parse_qs, unquote, urlparse


class MemoryGitHub:
    """A tiny repository holding commits, trees, blobs and one branch ref through the Git Data API."""

    def __init__(self, *, files: dict[str, bytes] | None = None, branch: str = "main"):
        self.branch = branch
        self.calls: list[tuple[str, str, object]] = []
        self.blobs: dict[str, bytes] = {}
        self.trees: dict[str, dict[str, tuple[str, str]]] = {}
        self.commits: dict[str, dict] = {}
        self.refs: dict[str, str] = {}
        self.counters: dict[str, int] = {}
        self.ref_update_status: int | None = None
        self._initialize(files or {})

    def _id(self, prefix: str) -> str:
        self.counters[prefix] = self.counters.get(prefix, 0) + 1
        return f"{prefix}-{self.counters[prefix]}"

    def _blob(self, content: bytes) -> str:
        digest = self._id("blob")
        self.blobs[digest] = content
        return digest

    def _tree(self, entries: dict[str, tuple[str, str]]) -> str:
        digest = self._id("tree")
        self.trees[digest] = dict(entries)
        return digest

    def _commit(self, tree: str, parents: list[str], message: str) -> str:
        digest = self._id("commit")
        self.commits[digest] = {"tree": tree, "parents": parents, "message": message}
        return digest

    def _initialize(self, files: dict[str, bytes]) -> None:
        entries = {path: (self._blob(content), "100644") for path, content in files.items()}
        tree = self._tree(entries)
        head = self._commit(tree, [], "initial commit")
        self.refs[self.branch] = head

    def snapshot(self, path_prefix: str = "") -> dict[str, bytes]:
        head = self.refs[self.branch]
        entries = self.trees[self.commits[head]["tree"]]
        return {
            path: self.blobs[sha]
            for path, (sha, _mode) in entries.items()
            if path.startswith(path_prefix)
        }

    def _tree_body(self, tree: str) -> dict:
        entries = self.trees[tree]
        return {
            "sha": tree,
            "tree": [
                {"path": path, "mode": mode, "type": "blob", "sha": sha}
                for path, (sha, mode) in sorted(entries.items())
            ],
            "truncated": False,
        }

    def __call__(self, url: str, token: str, *, method: str = "GET", payload: dict | None = None):
        parsed = urlparse(url)
        path = unquote(parsed.path)
        self.calls.append((method, path, payload))
        repo = "/repos/owner/config"
        if path == repo and method == "GET":
            return 200, {"default_branch": self.branch}
        if path.startswith(f"{repo}/git/ref/heads/"):
            branch = path.split("/git/ref/heads/", 1)[1]
            head = self.refs.get(branch)
            if head is None:
                return 404, {"message": "Not Found"}
            return 200, {"ref": f"refs/heads/{branch}", "object": {"sha": head, "type": "commit"}}
        if path.startswith(f"{repo}/git/commits/") and method == "GET":
            sha = path.split("/git/commits/", 1)[1]
            commit = self.commits.get(sha)
            if commit is None:
                return 404, {"message": "Not Found"}
            return 200, {"sha": sha, "tree": {"sha": commit["tree"]}, "parents": [{"sha": p} for p in commit["parents"]]}
        if path.startswith(f"{repo}/git/trees/") and method == "GET":
            tree = path.split("/git/trees/", 1)[1]
            if tree == "HEAD":
                head = self.refs[self.branch]
                tree = self.commits[head]["tree"]
            if tree not in self.trees:
                return 404, {"message": "Not Found"}
            return 200, self._tree_body(tree)
        if path == f"{repo}/git/blobs" and method == "POST":
            assert payload["encoding"] == "base64"
            content = base64.b64decode(payload["content"])
            blob = self._blob(content)
            return 201, {"sha": blob}
        if path.startswith(f"{repo}/git/blobs/") and method == "GET":
            sha = path.split("/git/blobs/", 1)[1]
            if sha not in self.blobs:
                return 404, {"message": "Not Found"}
            return 200, {"encoding": "base64", "content": base64.b64encode(self.blobs[sha]).decode("ascii")}
        if path == f"{repo}/git/trees" and method == "POST":
            base = payload.get("base_tree")
            entries = dict(self.trees.get(base, {}))
            for entry in payload["tree"]:
                if entry.get("sha") is None:
                    entries.pop(entry["path"], None)
                else:
                    entries[entry["path"]] = (entry["sha"], entry.get("mode", "100644"))
            tree = self._tree(entries)
            return 201, {"sha": tree}
        if path == f"{repo}/git/commits" and method == "POST":
            commit = self._commit(payload["tree"], list(payload["parents"]), payload["message"])
            return 201, {"sha": commit}
        if path.startswith(f"{repo}/git/refs/heads/") and method == "PATCH":
            branch = path.split("/git/refs/heads/", 1)[1]
            if self.ref_update_status is not None:
                return self.ref_update_status, {"message": "Update is not a fast forward"}
            commit = self.commits.get(payload["sha"])
            if commit is None:
                return 422, {"message": "Object does not exist"}
            current = self.refs.get(branch)
            if payload.get("force") is not True and current not in commit["parents"]:
                return 422, {"message": "Update is not a fast forward"}
            self.refs[branch] = payload["sha"]
            return 200, {"ref": f"refs/heads/{branch}", "object": {"sha": payload["sha"], "type": "commit"}}
        raise AssertionError(f"Unexpected request: {method} {url} query={parse_qs(parsed.query)} payload={payload}")

    def send(self, request):
        from sandbox.github import GitHubResponse

        payload = json.loads(request.body) if request.body else None
        status, body = self(request.url, "", method=request.method, payload=payload)
        return GitHubResponse(
            status=status,
            headers={},
            body=json.dumps(body).encode("utf-8"),
            url=request.url,
        )
