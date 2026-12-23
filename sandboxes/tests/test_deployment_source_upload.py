"""Both Vercel releases send the pinned commit's archive before the Factory Backend exports it (ADR 0203; issue #782)."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import httpx
import pytest

from sandbox.deployments import _source
from sandbox.deployments._progress import WaitingForProvider
from sandbox.deployments._runtime import DeploymentRuntime
from sandbox.deployments._vercel_release import VercelReleaseError, release_vercel_dashboards
from sandbox.preview_release import HostPreviewPlatform
from sandbox.vercel._source_archive import verify_archive

COMMIT = "a" * 40
AUTH = ("operator", "secret")
ARCHIVE = b"pinned-source-archive"
DEPLOY_REPLY = {"data": {
    "commit": COMMIT, "complete": False,
    "deployments": {"dashboard": {"id": "dpl-1", "state": "BUILDING", "verified": False}},
    "deployment_commits": {"dashboard": COMMIT},
}}


def _response(status: int = 200, payload: dict | None = None) -> httpx.Response:
    return httpx.Response(status, json=payload, request=httpx.Request("GET", "https://api.example"))


class Recorder:
    """Answers each expected request in order and records what was sent."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.calls: list[tuple[str, str, dict]] = []

    def __call__(self, method: str, url: str, **kwargs):
        self.calls.append((method, url, kwargs))
        if not self.replies:
            raise AssertionError(f"unexpected request {method} {url}")
        expected, response = self.replies.pop(0)
        assert url.endswith(expected), (url, expected)
        return response


def _git_env(home: Path) -> dict[str, str]:
    return {
        "PATH": os.environ.get("PATH", ""),
        "HOME": str(home),
        "GIT_CONFIG_GLOBAL": str(home / "gitconfig"),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@example.test",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@example.test",
    }


def _commit_repo(tmp_path: Path) -> tuple[Path, str]:
    env = _git_env(tmp_path)
    root = tmp_path / "repo"
    (root / "dashboard").mkdir(parents=True)
    (root / "dashboard" / "page.txt").write_text("page\n", encoding="utf-8")
    (root / "untracked.txt").write_text("not committed\n", encoding="utf-8")
    for args in (["init", "-q", "-b", "main"], ["add", "dashboard"], ["commit", "-q", "-m", "one"]):
        subprocess.run(["git", *args], cwd=root, env=env, check=True, capture_output=True)
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, env=env, check=True, capture_output=True, text=True)
    return root, head.stdout.strip()


def _clone_at(repo: Path, commit: str, destination: Path, home: Path) -> Path:
    env = _git_env(home)
    subprocess.run(["git", "clone", "-q", str(repo), str(destination)], check=True, capture_output=True, env=env)
    subprocess.run(["git", "-C", str(destination), "checkout", "-q", "--detach", commit],
                   check=True, capture_output=True, env=env)
    return destination


def _git_commit_id(data: bytes) -> str:
    """Git's own reading of the tar's commit header, which the Factory Backend also checks."""
    result = subprocess.run(["git", "get-tar-commit-id"], input=data, capture_output=True, check=True)
    return result.stdout.decode().strip()


def test_the_core_release_uploads_the_archive_before_it_asks_for_the_deploy():
    recorder = Recorder([
        ("/api/vercel/dashboards", _response(payload={"data": None})),
        (f"/api/vercel/source/{COMMIT}", _response(payload={"commit": COMMIT, "bytes": len(ARCHIVE)})),
        ("/api/vercel/dashboards/deploy", _response(payload=DEPLOY_REPLY)),
    ])

    with pytest.raises(WaitingForProvider):
        release_vercel_dashboards(
            domain="apps.example.com", values={}, auth=AUTH, commit=COMMIT, log=lambda _: None,
            kinds=["dashboard"], request=recorder, source_archive=lambda: ARCHIVE,
        )

    assert [(method, url.rsplit("/api", 1)[1]) for method, url, _ in recorder.calls] == [
        ("GET", "/vercel/dashboards"),
        ("PUT", f"/vercel/source/{COMMIT}"),
        ("POST", "/vercel/dashboards/deploy"),
    ]
    upload = recorder.calls[1][2]
    assert upload["content"] == ARCHIVE
    assert upload["headers"] == {"Content-Type": "application/x-tar"}
    assert upload["auth"] == AUTH


def test_a_factory_backend_without_the_upload_route_is_named_and_no_deploy_is_requested():
    recorder = Recorder([
        ("/api/vercel/dashboards", _response(payload={"data": None})),
        (f"/api/vercel/source/{COMMIT}", _response(status=404, payload={"detail": "Not Found"})),
    ])

    with pytest.raises(VercelReleaseError, match="does not accept source archive uploads"):
        release_vercel_dashboards(
            domain="apps.example.com", values={}, auth=AUTH, commit=COMMIT, log=lambda _: None,
            kinds=["dashboard"], request=recorder, source_archive=lambda: ARCHIVE,
        )

    assert [method for method, _, _ in recorder.calls] == ["GET", "PUT"]


def test_a_submission_without_an_archive_sends_no_upload_and_no_deploy():
    recorder = Recorder([("/api/vercel/dashboards", _response(payload={"data": None}))])

    with pytest.raises(VercelReleaseError, match="needs the pinned commit's source archive"):
        release_vercel_dashboards(
            domain="apps.example.com", values={}, auth=AUTH, commit=COMMIT, log=lambda _: None,
            kinds=["dashboard"], request=recorder,
        )

    assert [method for method, _, _ in recorder.calls] == ["GET"]


def test_the_runtime_archives_the_pinned_commit_from_its_checkout(tmp_path):
    repo, commit = _commit_repo(tmp_path)
    runtime = object.__new__(DeploymentRuntime)
    runtime.values = {}
    runtime._official = False
    runtime.checkout = lambda destination, pinned: _clone_at(repo, pinned, destination, tmp_path)

    data = runtime._release_archive(commit)

    verify_archive(data, commit)
    assert _git_commit_id(data) == commit


def test_the_runtime_repacks_an_official_release_tree_as_the_pinned_commit(tmp_path):
    runtime = object.__new__(DeploymentRuntime)
    runtime.values = {}
    runtime._official = True

    def verified_release_tree(destination: Path, pinned: str) -> Path:
        (destination / "dashboard").mkdir(parents=True)
        (destination / "dashboard" / "page.txt").write_text("page\n", encoding="utf-8")
        return destination

    runtime.checkout = verified_release_tree

    data = runtime._release_archive(COMMIT)

    verify_archive(data, COMMIT)
    assert _git_commit_id(data) == COMMIT


def test_the_preview_release_uploads_the_archive_of_its_pinned_checkout(tmp_path, monkeypatch):
    repo, commit = _commit_repo(tmp_path)
    monkeypatch.setattr(_source, "checkout",
                        lambda destination, pinned, values: _clone_at(repo, pinned, destination, tmp_path))
    recorder = Recorder([
        (f"/api/vercel/source/{commit}", _response(payload={"commit": commit, "bytes": 1})),
        ("/api/vercel/preview/release", _response(payload={
            "deployment_id": "dpl_9", "url": "factory-dashboard-9.vercel.app", "state": "BUILDING",
        })),
    ])
    values = {
        "WEB_UI_USERNAME": "operator", "WEB_UI_PASSWORD": "shared-pair",
        "STAGING_WEB_UI_USERNAME": "factory-preview", "STAGING_WEB_UI_PASSWORD": "pair",
        "APPS_BASE_DOMAIN": "apps.example.com",
    }

    release = HostPreviewPlatform(values, "apps.example.com", request=recorder).release(commit)

    assert release.deployment_id == "dpl_9"
    upload = recorder.calls[0]
    assert upload[0] == "PUT"
    assert upload[1] == f"https://preview-api.apps.example.com/api/vercel/source/{commit}"
    verify_archive(upload[2]["content"], commit)
    assert recorder.calls[1][1] == "https://preview-api.apps.example.com/api/vercel/preview/release"
