"""Saved sandbox/snapshot Factory commit status: GitHub is contacted only by an explicit refresh."""

from __future__ import annotations

from unittest.mock import patch

import httpx
import pytest

from sandbox.commit_status import CommitStatusNotConfigured, CommitStatusService
from sandbox.provider_snapshots import ProviderSnapshotStore

pytestmark = pytest.mark.slow_sandbox

MAIN_SHA = "1" * 40
OLD_SHA = "2" * 40
NEW_SHA = "3" * 40
REPO = "acme/software-factory"


def commit_json(sha: str, message: str, date: str = "2026-12-01T10:00:00Z") -> dict:
    return {
        "sha": sha,
        "html_url": f"https://github.com/{REPO}/commit/{sha}",
        "commit": {"message": message, "committer": {"date": date}},
    }


def compare_json(status: str, ahead_by: int, behind_by: int, *, base: str = OLD_SHA) -> dict:
    return {
        "status": status,
        "ahead_by": ahead_by,
        "behind_by": behind_by,
        "base_commit": commit_json(base, "feat: older work\n\nbody"),
    }


class FakeGitHub:
    """Routes GitHub REST paths to canned responses and records every request."""

    def __init__(self, *, main: httpx.Response | None = None, compare=None):
        self.requests: list[str] = []
        self.main = main or httpx.Response(200, json=commit_json(MAIN_SHA, "feat: newest"))
        self.compare = compare or httpx.Response(200, json=compare_json("ahead", 12, 0))

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request.url.path)
        if request.url.path.endswith("/commits/main"):
            return self.main
        if isinstance(self.compare, dict):
            base = request.url.path.rsplit("/compare/", 1)[-1].split("...")[0]
            return self.compare.get(base, httpx.Response(404, json={}))
        return self.compare

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self)


def service(tmp_path, github: FakeGitHub, *, repository=REPO, token=lambda: None):
    return CommitStatusService(
        ProviderSnapshotStore(tmp_path / "factory.db"),
        repository=(lambda: repository) if isinstance(repository, str) or repository is None else repository,
        token=token,
        transport=github.transport,
        clock=lambda: "2026-12-16T10:00:00Z",
    )


def test_configured_repository_and_token_use_the_wired_github_resolvers(monkeypatch):
    from sandbox.commit_status._service import configured_repository, configured_token

    monkeypatch.delenv("FACTORY_BACKEND_LOCAL", raising=False)
    monkeypatch.delenv("GH_ORG", raising=False)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.setenv("GH_ORG_NAME", "acme")
    monkeypatch.setenv("GH_TOKEN", "ghp_test")
    assert configured_repository() == f"acme/{REPO.split('/', 1)[1]}"
    assert configured_token() == "ghp_test"


def test_reads_never_contact_github_and_start_not_checked(tmp_path):
    github = FakeGitHub()
    saved = service(tmp_path, github).read_all()
    assert github.requests == []
    assert saved["sandboxes"]["configured"] is True
    assert saved["sandboxes"]["available"] is False
    assert saved["sandboxes"]["checked_at"] is None
    assert saved["sandboxes"]["revisions"] == {}
    assert saved["snapshots"]["available"] is False


def test_unconfigured_repository_reads_unconfigured_and_refresh_refuses(tmp_path):
    github = FakeGitHub()
    svc = service(tmp_path, github, repository=None)
    assert svc.read_all()["sandboxes"]["configured"] is False
    with pytest.raises(CommitStatusNotConfigured):
        svc.refresh("sandboxes", [OLD_SHA])
    assert github.requests == []


def test_refresh_fetches_main_once_and_each_distinct_creation_hash_once(tmp_path):
    github = FakeGitHub(compare={
        OLD_SHA: httpx.Response(200, json=compare_json("ahead", 12, 0, base=OLD_SHA)),
        NEW_SHA: httpx.Response(200, json=compare_json("identical", 0, 0, base=NEW_SHA)),
    })
    saved = service(tmp_path, github).refresh("sandboxes", [OLD_SHA, OLD_SHA.upper(), NEW_SHA, "unknown", OLD_SHA])
    assert github.requests == [
        f"/repos/{REPO}/commits/main",
        f"/repos/{REPO}/compare/{OLD_SHA}...{MAIN_SHA}",
        f"/repos/{REPO}/compare/{NEW_SHA}...{MAIN_SHA}",
    ]
    assert saved["section"] == "sandboxes"
    assert saved["checked_at"] == "2026-12-16T10:00:00Z"
    assert saved["error"] is None
    assert saved["main"]["sha"] == MAIN_SHA
    assert set(saved["revisions"]) == {OLD_SHA, NEW_SHA}
    behind = saved["revisions"][OLD_SHA]
    assert (behind["state"], behind["behind_main"], behind["ahead_of_main"]) == ("behind", 12, 0)
    assert behind["commit"]["sha"] == OLD_SHA
    assert saved["revisions"][NEW_SHA]["state"] == "up_to_date"


@pytest.mark.parametrize(
    ("github_status", "ahead_by", "behind_by", "state", "behind_main", "ahead_of_main"),
    [
        ("identical", 0, 0, "up_to_date", 0, 0),
        ("ahead", 3, 0, "behind", 3, 0),
        ("behind", 0, 2, "ahead", 0, 2),
        ("diverged", 5, 4, "diverged", 5, 4),
    ],
)
def test_states_are_from_the_sandbox_commits_point_of_view(
    tmp_path, github_status, ahead_by, behind_by, state, behind_main, ahead_of_main,
):
    github = FakeGitHub(compare=httpx.Response(200, json=compare_json(github_status, ahead_by, behind_by)))
    comparison = service(tmp_path, github).refresh("sandboxes", [OLD_SHA])["revisions"][OLD_SHA]
    assert (comparison["state"], comparison["behind_main"], comparison["ahead_of_main"]) == (
        state, behind_main, ahead_of_main,
    )


def test_a_missing_commit_marks_only_that_revision_unavailable(tmp_path):
    github = FakeGitHub(compare={
        OLD_SHA: httpx.Response(200, json=compare_json("ahead", 1, 0, base=OLD_SHA)),
        NEW_SHA: httpx.Response(404, json={"message": "Not Found"}),
    })
    saved = service(tmp_path, github).refresh("snapshots", [OLD_SHA, NEW_SHA])
    assert saved["revisions"][OLD_SHA]["state"] == "behind"
    assert saved["revisions"][NEW_SHA]["state"] == "unavailable"
    assert saved["revisions"][NEW_SHA]["error"] == "Commit not found on GitHub."
    assert saved["error"] is None and saved["checked_at"]


def test_sections_save_separately_and_saved_read_never_calls_github(tmp_path):
    github = FakeGitHub(compare={
        OLD_SHA: httpx.Response(200, json=compare_json("ahead", 4, 0, base=OLD_SHA)),
        NEW_SHA: httpx.Response(200, json=compare_json("identical", 0, 0, base=NEW_SHA)),
    })
    svc = service(tmp_path, github)
    sandboxes = svc.refresh("sandboxes", [OLD_SHA])
    assert sandboxes["revisions"][OLD_SHA]["behind_main"] == 4
    snapshots = svc.read_section("snapshots")
    assert snapshots["available"] is False and snapshots["revisions"] == {}
    refreshed = svc.refresh("snapshots", [NEW_SHA])
    assert refreshed["revisions"][NEW_SHA]["state"] == "up_to_date"
    assert svc.read_section("sandboxes")["revisions"][OLD_SHA]["behind_main"] == 4

    offline = FakeGitHub()
    reread = service(tmp_path, offline)
    assert reread.read_section("sandboxes")["revisions"][OLD_SHA]["behind_main"] == 4
    assert offline.requests == []


def test_failed_refresh_retains_previous_counts_and_records_the_error(tmp_path):
    github = FakeGitHub(compare=httpx.Response(200, json=compare_json("ahead", 7, 0, base=OLD_SHA)))
    store = ProviderSnapshotStore(tmp_path / "factory.db")
    times = iter(["2026-12-16T10:00:00Z", "2026-12-16T10:05:00Z"])
    first = CommitStatusService(
        store, repository=lambda: REPO, token=lambda: None, transport=github.transport, clock=lambda: next(times),
    ).refresh("sandboxes", [OLD_SHA])
    failed = CommitStatusService(
        store, repository=lambda: REPO, token=lambda: None,
        transport=FakeGitHub(main=httpx.Response(503, json={})).transport, clock=lambda: next(times),
    ).refresh("sandboxes", [OLD_SHA])
    assert failed["available"] is True
    assert failed["revisions"][OLD_SHA]["behind_main"] == 7
    assert failed["checked_at"] == first["checked_at"] == "2026-12-16T10:00:00Z"
    assert failed["attempted_at"] == "2026-12-16T10:05:00Z"
    assert failed["error"] == "GitHub returned HTTP 503."
    assert first["error"] is None


def test_routes_read_saved_without_github_and_refresh_only_on_post(tmp_path):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from sandbox.commit_status import create_router

    github = FakeGitHub(compare=httpx.Response(200, json=compare_json("ahead", 2, 0, base=OLD_SHA)))
    app = FastAPI()
    app.include_router(create_router(
        ProviderSnapshotStore(tmp_path / "factory.db"),
        repository=lambda: REPO,
        token=lambda: None,
        transport=github.transport,
        clock=lambda: "2026-12-16T10:00:00Z",
    ))
    client = TestClient(app)

    saved = client.get("/api/sandbox-commits")
    assert saved.status_code == 200
    assert github.requests == []
    assert saved.json()["sandboxes"]["available"] is False

    refreshed = client.post("/api/sandbox-commits/refresh", json={
        "section": "snapshots", "revisions": [OLD_SHA, OLD_SHA],
    })
    assert refreshed.status_code == 200
    assert github.requests == [
        f"/repos/{REPO}/commits/main",
        f"/repos/{REPO}/compare/{OLD_SHA}...{MAIN_SHA}",
    ]
    assert refreshed.json()["revisions"][OLD_SHA]["behind_main"] == 2

    off = FakeGitHub()
    # Configured service with an offline transport still reads the saved row without calling it.
    second_app = FastAPI()
    second_app.include_router(create_router(
        ProviderSnapshotStore(tmp_path / "factory.db"),
        repository=lambda: REPO,
        token=lambda: None,
        transport=off.transport,
    ))
    reread = TestClient(second_app).get("/api/sandbox-commits").json()
    assert off.requests == []
    assert reread["snapshots"]["revisions"][OLD_SHA]["behind_main"] == 2

    unconfigured = FastAPI()
    unconfigured.include_router(create_router(
        ProviderSnapshotStore(tmp_path / "factory.db"), repository=lambda: None,
    ))
    denied = TestClient(unconfigured).post("/api/sandbox-commits/refresh", json={
        "section": "sandboxes", "revisions": [OLD_SHA],
    })
    assert denied.status_code == 503


def test_features_from_launch_preserves_snapshot_source_commit_and_falls_back_for_fresh_backends():
    from sandbox.apps._features import features_from_launch
    from sandbox.core import LaunchRequest, LaunchResponse

    response = LaunchResponse(
        sandbox_id="sb-1", app_name="app", sandbox_name="app-1",
        software_factory_commit="D" * 40,
    )
    restored = features_from_launch(
        LaunchRequest(name="n", from_snapshot="im-source"), response, origin="snapshot",
    )
    assert restored.software_factory_commit == "d" * 40

    legacy_restore = features_from_launch(
        LaunchRequest(name="n", from_snapshot="im-legacy"),
        LaunchResponse(sandbox_id="sb-2", app_name="app", sandbox_name="app-2"),
        origin="snapshot",
    )
    assert legacy_restore.software_factory_commit is None

    with patch(
        "sandbox.apps._features.resolve_host_software_factory_provenance",
        return_value={"SOFTWARE_FACTORY_COMMIT": "E" * 40},
    ):
        fresh = features_from_launch(
            LaunchRequest(name="n"),
            LaunchResponse(sandbox_id="sb-3", app_name="app", sandbox_name="app-3"),
            origin="sandboxes",
        )
    assert fresh.software_factory_commit == "e" * 40
