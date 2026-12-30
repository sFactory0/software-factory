"""`claim-ids`: targeted ID parsing, PR metadata lookup, fail-all gating, deduplication, and exit codes."""

from __future__ import annotations

import json
import subprocess
from unittest.mock import patch

import pytest

from scripts.pending_work_claims import CLAIM_LABEL, GhError, UsageError, claim_comment, claim_ids, main
from scripts.pending_work_claims.github import GhClient
from scripts.pending_work_claims.model import parse_unique_id_list
from test_pending_work_claims import CLAIMED_AT, FakeGitHub, make_item

RESULT_KEYS = {"select", "ids", "claimed", "held", "failed", "refused"}
WAITING = ("blocked", "waiting-for-deployment")
APPROVED = ("blocked", "approved-action-pending")


def run_claim_ids(
    gh: FakeGitHub,
    tmp_path,
    *,
    select: str = "ready-for-agent",
    ids: tuple[int, ...] = (1,),
    thread: str = "t-me",
):
    return claim_ids(
        gh,
        thread_id=thread,
        select=select,
        ids=ids,
        claimed_at=CLAIMED_AT,
        lock_path=tmp_path / "claim.lock",
        poll_seconds=0.01,
    )


@pytest.mark.parametrize(("raw", "expected"), [("42", (42,)), ("42,57", (42, 57))])
def test_parse_unique_id_list_accepts_non_empty_unique_positive_ids(raw, expected):
    assert parse_unique_id_list(raw) == expected


@pytest.mark.parametrize("raw", ["", "0", "abc", "#42", "42,42", "42, 57", "42,"])
def test_parse_unique_id_list_rejects_empty_bad_and_duplicate_ids(raw):
    with pytest.raises(UsageError):
        parse_unique_id_list(raw)


def test_gh_client_get_item_fetches_pr_base_and_draft_and_skips_pulls_for_issues():
    client = GhClient("o/r")
    calls: list[list[str]] = []
    issue_payload = {
        "number": 10,
        "title": "issue 10",
        "body": "body",
        "labels": [{"name": "ready-for-agent"}],
        "created_at": "2026-12-30T00:00:00Z",
        "html_url": "https://github.test/o/r/issues/10",
        "state": "open",
    }
    pr_issue_payload = {**issue_payload, "number": 20, "pull_request": {"url": "https://api.test/pulls/20"}}
    pr_payload = {"base": {"ref": "release"}, "draft": True}

    def fake_run(cmd, **_kwargs):
        calls.append(cmd)
        target = cmd[-1]
        if target.endswith("/issues/10"):
            return subprocess.CompletedProcess(cmd, 0, json.dumps(issue_payload), "")
        if target.endswith("/issues/20"):
            return subprocess.CompletedProcess(cmd, 0, json.dumps(pr_issue_payload), "")
        if target.endswith("/pulls/20"):
            return subprocess.CompletedProcess(cmd, 0, json.dumps(pr_payload), "")
        raise AssertionError(f"unexpected gh command: {cmd}")

    with patch("scripts.pending_work_claims.github.subprocess.run", side_effect=fake_run):
        issue = client.get_item(10)
        pr = client.get_item(20)

    assert issue is not None and issue.kind == "issue" and issue.base == "" and issue.is_draft is False
    assert pr is not None and pr.kind == "pr" and pr.base == "release" and pr.is_draft is True
    assert [cmd[-1] for cmd in calls] == [
        "repos/o/r/issues/10",
        "repos/o/r/issues/20",
        "repos/o/r/pulls/20",
    ]


def test_gh_client_get_item_returns_none_on_pr_404_and_raises_on_non_404():
    client = GhClient("o/r")
    pr_issue_payload = {
        "number": 20,
        "title": "pr 20",
        "body": "",
        "labels": [],
        "created_at": "2026-12-30T00:00:00Z",
        "html_url": "https://github.test/o/r/pull/20",
        "state": "open",
        "pull_request": {"url": "https://api.test/pulls/20"},
    }

    def fake_404(cmd, **_kwargs):
        if cmd[-1].endswith("/issues/20"):
            return subprocess.CompletedProcess(cmd, 0, json.dumps(pr_issue_payload), "")
        return subprocess.CompletedProcess(cmd, 1, "", "gh: Not Found (HTTP 404)")

    def fake_500(cmd, **_kwargs):
        if cmd[-1].endswith("/issues/20"):
            return subprocess.CompletedProcess(cmd, 0, json.dumps(pr_issue_payload), "")
        return subprocess.CompletedProcess(cmd, 1, "", "HTTP 500 Internal Server Error")

    with patch("scripts.pending_work_claims.github.subprocess.run", side_effect=fake_404):
        assert client.get_item(20) is None
    with patch("scripts.pending_work_claims.github.subprocess.run", side_effect=fake_500):
        with pytest.raises(GhError, match="HTTP 500"):
            client.get_item(20)


def test_claim_ids_open_accepts_any_state_label_and_reports_linked_members(tmp_path):
    gh = FakeGitHub(
        [
            make_item(1, labels=("blocked",)),
            make_item(2, labels=()),
            make_item(3, labels=("ready-for-agent",)),
            make_item(50, kind="pr", labels=("blocked",), body="Refs #1."),
        ]
    )

    result = run_claim_ids(gh, tmp_path, select="open", ids=(1, 2, 3))

    assert set(result) == RESULT_KEYS
    assert result["select"] == "open"
    assert result["ids"] == [1, 2, 3]
    assert result["held"] == [] and result["failed"] == [] and result["refused"] == []
    assert [(r["number"], r["linked_issues"], r["linked_prs"]) for r in result["claimed"]] == [
        (1, [], [50]),
        (2, [], []),
        (3, [], []),
    ]
    assert gh.claimed_numbers() == {1, 2, 3, 50}
    for number in (1, 2, 3, 50):
        assert [body for _, body in gh.comments_by_number[number]] == [claim_comment("t-me", CLAIMED_AT)]


def test_claim_ids_ready_claims_linked_blocked_partner_and_deduplicates_requested_group(tmp_path):
    gh = FakeGitHub(
        [
            make_item(20, labels=("ready-for-agent",)),
            make_item(21, labels=("blocked",)),
            make_item(50, kind="pr", labels=("ready-for-agent",), body="Refs #20 and #21."),
        ]
    )

    result = run_claim_ids(gh, tmp_path, select="ready-for-agent", ids=(20, 50))

    assert result["held"] == [] and result["failed"] == [] and result["refused"] == []
    assert [(r["number"], r["linked_issues"], r["linked_prs"]) for r in result["claimed"]] == [
        (20, [21], [50]),
    ]
    assert gh.claimed_numbers() == {20, 21, 50}


def test_claim_ids_deploy_allows_deploy_set_and_refuses_waiting_pr_or_plain_items_with_redirect(tmp_path):
    ok_gh = FakeGitHub(
        [
            make_item(1, labels=WAITING),
            make_item(2, labels=APPROVED),
            make_item(3, kind="pr", labels=APPROVED),
        ]
    )
    ok = run_claim_ids(ok_gh, tmp_path, select="deploy", ids=(1, 2, 3))
    assert [r["number"] for r in ok["claimed"]] == [1, 2, 3]
    assert ok["refused"] == [] and ok["held"] == [] and ok["failed"] == []

    bad_gh = FakeGitHub(
        [
            make_item(1, labels=WAITING),
            make_item(4, kind="pr", labels=WAITING),
            make_item(5, labels=("blocked",)),
            make_item(6, labels=("ready-for-agent",)),
        ]
    )
    bad = run_claim_ids(bad_gh, tmp_path, select="deploy", ids=(1, 4, 5, 6))
    assert bad["claimed"] == [] and bad["held"] == [] and bad["failed"] == []
    assert bad["refused"] == [
        {
            "number": 4,
            "kind": "pr",
            "reason": "waiting-for-deployment applies to issues only, not pull requests; run $create-pending-work #4 first",
        },
        {
            "number": 5,
            "kind": "issue",
            "reason": "not eligible for deploy phase (needs waiting-for-deployment issue or approved-action-pending item); run $create-pending-work #5 first",
        },
        {
            "number": 6,
            "kind": "issue",
            "reason": "not eligible for deploy phase (needs waiting-for-deployment issue or approved-action-pending item); run $create-pending-work #6 first",
        },
    ]
    assert bad_gh.writes() == []


def test_claim_ids_ready_or_deploy_accepts_union_and_refuses_waiting_pr_or_plain_blocked_with_redirect(tmp_path):
    ok_gh = FakeGitHub(
        [
            make_item(1, labels=("ready-for-agent",)),
            make_item(2, labels=("ready-for-agent", "waiting-for-deployment")),
            make_item(3, labels=WAITING),
            make_item(4, labels=APPROVED),
            make_item(5, kind="pr", labels=APPROVED),
            make_item(6, kind="pr", labels=("ready-for-agent",)),
        ]
    )
    ok = run_claim_ids(ok_gh, tmp_path, select="ready-or-deploy", ids=(1, 2, 3, 4, 5, 6))
    assert ok["select"] == "ready-or-deploy"
    assert [r["number"] for r in ok["claimed"]] == [1, 2, 3, 4, 5, 6]
    assert ok["refused"] == [] and ok["held"] == [] and ok["failed"] == []
    assert ok_gh.claimed_numbers() == {1, 2, 3, 4, 5, 6}

    bad_gh = FakeGitHub(
        [
            make_item(1, labels=("ready-for-agent",)),
            make_item(7, kind="pr", labels=WAITING),
            make_item(8, labels=("blocked",)),
        ]
    )
    bad = run_claim_ids(bad_gh, tmp_path, select="ready-or-deploy", ids=(1, 7, 8))
    assert bad["claimed"] == [] and bad["held"] == [] and bad["failed"] == []
    assert bad["refused"] == [
        {
            "number": 7,
            "kind": "pr",
            "reason": "waiting-for-deployment applies to issues only, not pull requests; run $create-pending-work #7 first",
        },
        {
            "number": 8,
            "kind": "issue",
            "reason": (
                "not eligible for complete-pending-work with deploy (needs ready-for-agent, waiting-for-deployment "
                "issue, or approved-action-pending item); run $create-pending-work #8 first"
            ),
        },
    ]
    assert bad_gh.writes() == []


def test_cli_claim_ids_ready_or_deploy_refuses_plain_blocked_with_exit_two_and_zero_writes(tmp_path, capsys):
    gh = FakeGitHub([make_item(1, labels=("ready-for-agent",)), make_item(2, labels=("blocked",))])

    code = main(
        ["claim-ids", "--repo", "o/r", "--select", "ready-or-deploy", "--ids", "1,2"],
        environ={"T3CODE_THREAD_ID": "t-cli"},
        gh_factory=lambda _repo: gh,
        lock_dir=tmp_path,
    )

    result = json.loads(capsys.readouterr().out)
    assert code == 2
    assert result["select"] == "ready-or-deploy"
    assert result["claimed"] == []
    assert result["refused"] == [
        {
            "number": 2,
            "kind": "issue",
            "reason": (
                "not eligible for complete-pending-work with deploy (needs ready-for-agent, waiting-for-deployment "
                "issue, or approved-action-pending item); run $create-pending-work #2 first"
            ),
        }
    ]
    assert gh.writes() == []


def test_claim_ids_fail_all_pre_claim_check_writes_nothing_and_cli_exits_two(tmp_path, capsys):
    gh = FakeGitHub(
        [
            make_item(1, labels=("ready-for-agent",)),
            make_item(2, labels=("ready-for-agent",), state="closed"),
            make_item(3, kind="pr", labels=("ready-for-agent",), draft=True),
            make_item(4, kind="pr", labels=("ready-for-agent",), base="release"),
            make_item(5, labels=("ready-for-agent", CLAIM_LABEL)),
            make_item(6, labels=("blocked",)),
            make_item(7, labels=("ready-for-agent",)),
            make_item(70, kind="pr", labels=("ready-for-agent", CLAIM_LABEL), body="Refs #7."),
        ]
    )

    code = main(
        ["claim-ids", "--repo", "o/r", "--select", "ready-for-agent", "--ids", "1,99,2,3,4,5,6,7"],
        environ={"T3CODE_THREAD_ID": "t-cli"},
        gh_factory=lambda _repo: gh,
        lock_dir=tmp_path,
    )

    captured = capsys.readouterr()
    result = json.loads(captured.out)
    assert code == 2
    assert captured.err == ""
    assert result["claimed"] == [] and result["failed"] == []
    assert result["held"] == [5, 7, 70]
    assert result["refused"] == [
        {"number": 99, "kind": None, "reason": "not found"},
        {"number": 2, "kind": "issue", "reason": "closed"},
        {"number": 3, "kind": "pr", "reason": "draft pull request"},
        {"number": 4, "kind": "pr", "reason": "pull request targets 'release', not 'main'"},
        {"number": 5, "kind": "issue", "reason": "already claimed"},
        {"number": 6, "kind": "issue", "reason": "missing label ready-for-agent; run $create-pending-work #6 first"},
        {"number": 7, "kind": "issue", "reason": "linked #70 already claimed"},
    ]
    assert gh.writes() == []


def test_claim_ids_partial_failure_rolls_back_failed_group_skips_shared_partner_and_exits_one(tmp_path, capsys):
    gh = FakeGitHub(
        [
            make_item(10, labels=("ready-for-agent",)),
            make_item(20, labels=("ready-for-agent",)),
            make_item(50, kind="pr", labels=("ready-for-agent",), body="Refs #20."),
        ],
        comment_errors={20: RuntimeError("boom")},
    )

    code = main(
        ["claim-ids", "--repo", "o/r", "--select", "ready-for-agent", "--ids", "10,20,50"],
        environ={"T3CODE_THREAD_ID": "t-cli"},
        gh_factory=lambda _repo: gh,
        lock_dir=tmp_path,
    )

    result = json.loads(capsys.readouterr().out)
    assert code == 1
    assert [r["number"] for r in result["claimed"]] == [10]
    assert result["held"] == [] and result["refused"] == []
    assert result["failed"] == [
        {"number": 20, "error": "boom"},
        {"number": 50, "error": "shared linked group failed"},
    ]
    assert gh.claimed_numbers() == {10}
    assert gh.items[20].labels == frozenset({"ready-for-agent"})
    assert gh.comments_by_number[20] == []
    assert gh.items[50].labels == frozenset({"ready-for-agent"})


def test_claim_ids_returns_failed_with_no_writes_when_reads_raise(tmp_path):
    class FailingListGitHub(FakeGitHub):
        def open_items(self):
            raise GhError("list failed")

    class FailingItemGitHub(FakeGitHub):
        def get_item(self, number):
            if number == 2:
                raise GhError("get failed")
            return super().get_item(number)

    list_gh = FailingListGitHub([make_item(1), make_item(2)])
    list_result = run_claim_ids(list_gh, tmp_path, ids=(1, 2))
    assert list_result["claimed"] == [] and list_result["refused"] == [] and list_result["held"] == []
    assert list_result["failed"] == [{"number": 1, "error": "list failed"}, {"number": 2, "error": "list failed"}]
    assert list_gh.writes() == []

    item_gh = FailingItemGitHub([make_item(1), make_item(2)])
    item_result = run_claim_ids(item_gh, tmp_path, ids=(1, 2))
    assert item_result["claimed"] == [] and item_result["refused"] == [] and item_result["held"] == []
    assert item_result["failed"] == [{"number": 2, "error": "get failed"}]
    assert item_gh.writes() == []


@pytest.mark.parametrize(
    ("kwargs", "match"),
    [
        ({"select": "sideways", "ids": (1,)}, "--select"),
        ({"select": "open", "ids": ()}, "--ids"),
        ({"select": "open", "ids": (0,)}, "--ids"),
        ({"select": "open", "ids": (True,)}, "--ids"),
        ({"select": "open", "ids": (5, 5)}, "duplicate"),
    ],
)
def test_claim_ids_validates_arguments_before_lock_or_gh(tmp_path, kwargs, match):
    gh = FakeGitHub([make_item(1)])
    with pytest.raises(UsageError, match=match):
        claim_ids(gh, thread_id="t-me", claimed_at=CLAIMED_AT, lock_path=tmp_path / "claim.lock", **kwargs)
    assert not (tmp_path / "claim.lock").exists()
    assert gh.writes() == []


@pytest.mark.parametrize(
    ("environ", "ids"),
    [({}, "1"), ({"T3CODE_THREAD_ID": "t-cli"}, "0"), ({"T3CODE_THREAD_ID": "t-cli"}, "5,5")],
)
def test_cli_claim_ids_rejects_missing_thread_id_and_bad_ids_without_calling_gh(tmp_path, capsys, environ, ids):
    def never_called(_repo):
        raise AssertionError("gh must not be called")

    code = main(
        ["claim-ids", "--repo", "o/r", "--select", "open", "--ids", ids],
        environ=environ,
        gh_factory=never_called,
        lock_dir=tmp_path,
    )

    assert code == 2
    assert capsys.readouterr().err


def test_claim_ids_shared_open_issue_across_two_prs_is_claimed_once(tmp_path):
    gh = FakeGitHub(
        [
            make_item(20, labels=("ready-for-agent",)),
            make_item(22, labels=("ready-for-agent",)),
            make_item(50, kind="pr", labels=("ready-for-agent",), body="Refs #20."),
            make_item(51, kind="pr", labels=("ready-for-agent",), body="Refs #20 and #22."),
        ]
    )

    result = run_claim_ids(gh, tmp_path, select="ready-for-agent", ids=(50, 51))

    assert result["held"] == [] and result["failed"] == [] and result["refused"] == []
    assert [(r["number"], r["linked_issues"], r["linked_prs"]) for r in result["claimed"]] == [
        (50, [20], []),
        (51, [22], []),
    ]
    assert gh.claimed_numbers() == {20, 22, 50, 51}
    assert [body for _, body in gh.comments_by_number[20]] == [claim_comment("t-me", CLAIMED_AT)]


def test_claim_ids_partial_failure_on_second_pr_preserves_shared_already_claimed_issue(tmp_path, capsys):
    gh = FakeGitHub(
        [
            make_item(20, labels=("ready-for-agent",)),
            make_item(22, labels=("ready-for-agent",)),
            make_item(50, kind="pr", labels=("ready-for-agent",), body="Refs #20."),
            make_item(51, kind="pr", labels=("ready-for-agent",), body="Refs #20 and #22."),
            make_item(53, kind="pr", labels=("ready-for-agent",), body="Refs #20."),
        ],
        comment_errors={22: RuntimeError("boom")},
    )

    code = main(
        ["claim-ids", "--repo", "o/r", "--select", "ready-for-agent", "--ids", "50,51,53"],
        environ={"T3CODE_THREAD_ID": "t-cli"},
        gh_factory=lambda _repo: gh,
        lock_dir=tmp_path,
    )

    result = json.loads(capsys.readouterr().out)
    assert code == 1
    assert [(r["number"], r["linked_issues"], r["linked_prs"]) for r in result["claimed"]] == [
        (50, [20], []),
        (53, [], []),
    ]
    assert result["failed"] == [{"number": 51, "error": "boom"}]
    assert result["held"] == [] and result["refused"] == []
    assert gh.claimed_numbers() == {20, 50, 53}
    assert len(gh.comments_by_number[20]) == 1
    assert "<!-- pending-work:claim thread=t-cli " in gh.comments_by_number[20][0][1]
    assert CLAIM_LABEL not in gh.items[51].labels and gh.comments_by_number[51] == []
    assert CLAIM_LABEL not in gh.items[22].labels and gh.comments_by_number[22] == []
