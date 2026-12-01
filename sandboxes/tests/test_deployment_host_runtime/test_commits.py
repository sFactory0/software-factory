"""Saved Commit Comparison: GitHub is contacted only by an explicit refresh."""

import json
import stat
import threading
import time

import httpx
import pytest

from sandbox.deployment_host._commits import CACHE_FILE, CommitComparisons, CommitLookupNotConfigured

MAIN_SHA = "1" * 40
OLD_SHA = "2" * 40
REPO = "acme/software-factory"


def commit_json(sha, message, date):
    return {
        "sha": sha,
        "html_url": f"https://github.com/{REPO}/commit/{sha}",
        "commit": {"message": message, "committer": {"date": date}},
    }


def compare_json(status, ahead_by, behind_by, base=OLD_SHA):
    return {
        "status": status,
        "ahead_by": ahead_by,
        "behind_by": behind_by,
        "base_commit": commit_json(base, "feat: older work\n\nlong body", "2026-11-30T08:00:00Z"),
    }


class FakeGitHub:
    """Routes GitHub REST paths to canned responses and records every request."""

    def __init__(self, main=None, compare=None):
        self.requests = []
        self.main = main or httpx.Response(200, json=commit_json(MAIN_SHA, "feat: newest\n\nbody", "2026-12-01T10:59:03Z"))
        self.compare = compare or httpx.Response(200, json=compare_json("ahead", 12, 0))

    def __call__(self, request):
        self.requests.append(request.url.path)
        return self.main if request.url.path.endswith("/commits/main") else self.compare

    @property
    def transport(self):
        return httpx.MockTransport(self)


def service(tmp_path, github, org="acme"):
    return CommitComparisons(root=tmp_path, env={"GH_ORG_NAME": org}, transport=github.transport)


def test_current_never_contacts_github_and_starts_empty(tmp_path):
    github = FakeGitHub()
    record = service(tmp_path, github).current()
    assert github.requests == []
    assert (record.repository, record.configured) == (REPO, True)
    assert record.last_success_at is None and record.main is None and record.deployed is None


def test_current_reports_unconfigured_repository(tmp_path):
    record = CommitComparisons(root=tmp_path, env={}).current()
    assert record.configured is False and record.repository is None


def test_refresh_saves_main_deployed_and_commit_counts(tmp_path):
    github = FakeGitHub()
    saved = service(tmp_path, github).refresh(OLD_SHA)
    assert github.requests == [f"/repos/{REPO}/commits/main", f"/repos/{REPO}/compare/{OLD_SHA}...{MAIN_SHA}"]
    assert saved.main.sha == MAIN_SHA and saved.main.short == "1111111"
    assert saved.main.committed_at == "2026-12-01T10:59:03Z"
    assert saved.deployed.commit.sha == OLD_SHA and saved.deployed.dirty is False
    assert saved.deployed.commit.message.startswith("feat: older work")
    assert (saved.comparison.state, saved.comparison.behind_main, saved.comparison.ahead_of_main) == ("behind", 12, 0)
    assert saved.last_success_at and saved.last_failure is None


def test_saved_comparison_is_read_back_without_github(tmp_path):
    first = service(tmp_path, FakeGitHub())
    first.refresh(OLD_SHA)
    offline = FakeGitHub()
    reread = service(tmp_path, offline).current()
    assert offline.requests == []
    assert reread.main.sha == MAIN_SHA and reread.deployed.requested == OLD_SHA


def test_cache_file_is_private_valid_json(tmp_path):
    service(tmp_path, FakeGitHub()).refresh(OLD_SHA)
    path = tmp_path / CACHE_FILE
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert json.loads(path.read_text())["repository"] == REPO
    assert [p.name for p in tmp_path.iterdir()] == [CACHE_FILE]


@pytest.mark.parametrize(
    ("github_status", "ahead_by", "behind_by", "state", "behind_main", "ahead_of_main"),
    [
        ("identical", 0, 0, "up_to_date", 0, 0),
        ("ahead", 3, 0, "behind", 3, 0),
        ("behind", 0, 2, "ahead", 0, 2),
        ("diverged", 5, 4, "diverged", 5, 4),
    ],
)
def test_states_are_expressed_from_the_deployed_commits_point_of_view(
    tmp_path, github_status, ahead_by, behind_by, state, behind_main, ahead_of_main,
):
    github = FakeGitHub(compare=httpx.Response(200, json=compare_json(github_status, ahead_by, behind_by)))
    comparison = service(tmp_path, github).refresh(OLD_SHA).comparison
    assert (comparison.state, comparison.behind_main, comparison.ahead_of_main) == (state, behind_main, ahead_of_main)


def test_dirty_label_compares_its_base_commit_and_is_marked_modified(tmp_path):
    github = FakeGitHub()
    saved = service(tmp_path, github).refresh("ABC1234*")
    assert github.requests[1] == f"/repos/{REPO}/compare/abc1234...{MAIN_SHA}"
    assert saved.deployed.dirty is True and saved.deployed.requested == "ABC1234*"


def test_commit_missing_on_github_updates_main_only(tmp_path):
    github = FakeGitHub(compare=httpx.Response(404, json={"message": "Not Found"}))
    saved = service(tmp_path, github).refresh("deadbeef*")
    assert saved.main.sha == MAIN_SHA and saved.last_success_at
    assert saved.deployed.commit is None and saved.deployed.failure.reason == "commit_not_found"
    assert saved.comparison is None and saved.last_failure is None


@pytest.mark.parametrize(("label", "reason"), [(None, "no_live_commit"), ("  ", "no_live_commit"), ("unknown", "invalid_live_commit")])
def test_unusable_live_label_skips_the_comparison_call(tmp_path, label, reason):
    github = FakeGitHub()
    saved = service(tmp_path, github).refresh(label)
    assert github.requests == [f"/repos/{REPO}/commits/main"]
    assert saved.main.sha == MAIN_SHA and saved.deployed.failure.reason == reason


def test_rate_limit_keeps_saved_data_and_records_reset_time(tmp_path):
    good = service(tmp_path, FakeGitHub())
    first = good.refresh(OLD_SHA)
    limited = httpx.Response(403, headers={"x-ratelimit-remaining": "0", "x-ratelimit-reset": "1796000000"}, json={})
    failed = service(tmp_path, FakeGitHub(main=limited)).refresh(OLD_SHA)
    assert failed.last_failure.reason == "rate_limited"
    assert failed.last_failure.reset_at == "2026-11-30T00:53:20Z"
    assert failed.last_success_at == first.last_success_at
    assert failed.main.sha == MAIN_SHA and failed.deployed.commit.sha == OLD_SHA
    assert service(tmp_path, FakeGitHub()).current().last_failure.reason == "rate_limited"


def test_unreachable_github_before_any_success_leaves_only_the_failure(tmp_path):
    def handler(request):
        raise httpx.ConnectError("offline", request=request)

    github = CommitComparisons(root=tmp_path, env={"GH_ORG_NAME": "acme"}, transport=httpx.MockTransport(handler))
    saved = github.refresh(OLD_SHA)
    assert saved.last_failure.reason == "unreachable" and saved.last_success_at is None
    assert saved.main is None and saved.last_attempt_at


def test_missing_repository_is_reported(tmp_path):
    github = FakeGitHub(main=httpx.Response(404, json={}))
    assert service(tmp_path, github).refresh(OLD_SHA).last_failure.reason == "repository_not_found"


def test_server_error_does_not_replace_saved_data(tmp_path):
    service(tmp_path, FakeGitHub()).refresh(OLD_SHA)
    failed = service(tmp_path, FakeGitHub(compare=httpx.Response(502))).refresh(OLD_SHA)
    assert failed.last_failure.reason == "github_error" and failed.main.sha == MAIN_SHA


def test_refresh_requires_a_valid_organization(tmp_path):
    with pytest.raises(CommitLookupNotConfigured):
        CommitComparisons(root=tmp_path, env={"GH_ORG_NAME": "bad org!"}).refresh(OLD_SHA)


def test_saved_result_for_another_repository_is_ignored(tmp_path):
    service(tmp_path, FakeGitHub()).refresh(OLD_SHA)
    other = CommitComparisons(root=tmp_path, env={"GH_ORG_NAME": "other"}).current()
    assert other.repository == "other/software-factory" and other.main is None


def test_corrupt_saved_file_reads_as_empty(tmp_path):
    (tmp_path / CACHE_FILE).write_text("{not json")
    assert service(tmp_path, FakeGitHub()).current().main is None


def test_overlapping_refreshes_share_one_github_lookup(tmp_path):
    started, release = threading.Event(), threading.Event()
    calls = []

    def handler(request):
        calls.append(request.url.path)
        if request.url.path.endswith("/commits/main"):
            started.set()
            release.wait(5)
            return httpx.Response(200, json=commit_json(MAIN_SHA, "feat: newest", "2026-12-01T10:59:03Z"))
        return httpx.Response(200, json=compare_json("ahead", 1, 0))

    comparisons = CommitComparisons(root=tmp_path, env={"GH_ORG_NAME": "acme"}, transport=httpx.MockTransport(handler))
    results = []
    first = threading.Thread(target=lambda: results.append(comparisons.refresh(OLD_SHA)))
    second = threading.Thread(target=lambda: results.append(comparisons.refresh(OLD_SHA)))
    first.start()
    assert started.wait(5)
    second.start()
    time.sleep(0.3)
    release.set()
    first.join(5)
    second.join(5)
    assert len(results) == 2 and results[0] == results[1]
    assert calls.count(f"/repos/{REPO}/commits/main") == 1
