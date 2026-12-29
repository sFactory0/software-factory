"""T3 thread id validation for the pending-work claim helper: encoded ids, parsing, and releases."""

from __future__ import annotations

import json

import pytest

from test_pending_work_claims import CLAIMED_AT, FakeGitHub, claim_comment_for, make_item, run_walk

from scripts.pending_work_claims import CLAIM_LABEL, claim_comment, main, release_named, release_own
from scripts.pending_work_claims.model import CLAIM_MARKER, THREAD_ID, THREAD_ID_MAX_LENGTH, claim_owner

pytestmark = pytest.mark.slow_sandbox

UUID_ID = "3f2c1b7a-9d4e-4c6b-8a1f-2e5d7c9b0a13"
SUBAGENT_ID = "thread:subagent:a1b2c3d4e5f60718"
DELEGATED_ID = f"thread:delegated-task:command%3Amcp%3A{UUID_ID}%3Adelegate-task%3A{UUID_ID}"
COLON_PERCENT_ID = "thread:abc:def%3aghi"
MAX_LENGTH_ID = "a" * THREAD_ID_MAX_LENGTH
VALID_IDS = [
    pytest.param("t-me", id="old-t-me"),
    pytest.param(UUID_ID, id="uuid"),
    pytest.param(SUBAGENT_ID, id="subagent"),
    pytest.param(DELEGATED_ID, id="delegated-task-129"),
    pytest.param(COLON_PERCENT_ID, id="colon-percent"),
    pytest.param(MAX_LENGTH_ID, id="length-512"),
]
INVALID_IDS = [
    pytest.param("", id="empty"),
    pytest.param("   ", id="blank-spaces"),
    pytest.param("\t", id="blank-tab"),
    pytest.param("thread id", id="embedded-space"),
    pytest.param("thread\tid", id="embedded-tab"),
    pytest.param("thread\nid", id="embedded-newline"),
    pytest.param("t-me\n", id="trailing-newline"),
    pytest.param("thread:<x>", id="angle-brackets"),
    pytest.param("thread:>x", id="close-angle"),
    pytest.param("thread:`x`", id="backtick"),
    pytest.param("<!--", id="html-comment-open"),
    pytest.param("thread:<!--:x", id="embedded-html-comment-open"),
    pytest.param("thread:%", id="percent-alone"),
    pytest.param("thread:%2", id="percent-short"),
    pytest.param("thread:%zz", id="percent-non-hex"),
    pytest.param("thread:%2G", id="percent-half-hex"),
    pytest.param("thread:", id="trailing-colon"),
    pytest.param(":thread", id="leading-colon"),
    pytest.param("thread::subagent", id="empty-colon-segment"),
    pytest.param(":", id="only-colon"),
    pytest.param("a" * (THREAD_ID_MAX_LENGTH + 1), id="length-513"),
    pytest.param("thread:" + "a" * (THREAD_ID_MAX_LENGTH - 6), id="colon-length-513"),
    pytest.param("thread/sub", id="path-slash"),
    pytest.param("thread?x", id="query-mark"),
]


@pytest.mark.parametrize("thread_id", VALID_IDS)
def test_thread_id_accepts_valid_t3_ids(thread_id):
    assert len(thread_id) <= THREAD_ID_MAX_LENGTH
    assert THREAD_ID.fullmatch(thread_id) is not None


@pytest.mark.parametrize("thread_id", INVALID_IDS)
def test_thread_id_rejects_malformed_or_overlong_ids(thread_id):
    assert THREAD_ID.fullmatch(thread_id) is None


@pytest.mark.parametrize("thread_id", INVALID_IDS)
def test_claim_marker_rejects_malformed_or_overlong_ids(thread_id):
    body = f"<!-- pending-work:claim thread={thread_id} claimed_at=2026-12-25T10:00:00Z -->"

    assert CLAIM_MARKER.search(body) is None
    assert claim_owner(body) is None


@pytest.mark.parametrize("thread_id", VALID_IDS)
def test_claim_comment_roundtrips_each_valid_thread_id_as_claim_owner(thread_id):
    assert claim_owner(claim_comment(thread_id, CLAIMED_AT)) == thread_id


@pytest.mark.parametrize(
    "thread_id",
    [SUBAGENT_ID, DELEGATED_ID, COLON_PERCENT_ID, MAX_LENGTH_ID],
    ids=["subagent", "delegated-task-129", "colon-percent", "length-512"],
)
def test_cli_walk_dry_run_accepts_colon_percent_and_long_t3_thread_ids(tmp_path, capsys, thread_id):
    gh = FakeGitHub([make_item(1)])
    calls = []

    def gh_factory(repo):
        calls.append(repo)
        return gh

    code = main(
        ["walk", "--repo", "o/r", "--select", "ready-for-agent", "--count", "1", "--dry-run"],
        environ={"T3CODE_THREAD_ID": thread_id},
        gh_factory=gh_factory,
        lock_dir=tmp_path,
    )

    captured = capsys.readouterr()
    result = json.loads(captured.out)
    assert code == 0
    assert calls == ["o/r"]
    assert captured.err == ""
    assert result["dry_run"] is True
    assert [row["number"] for row in result["claimed"]] == [1]
    assert gh.writes() == []


@pytest.mark.parametrize(
    "thread_id",
    ["", "   ", "thread:", "thread:%zz", "thread:<x>", "a" * (THREAD_ID_MAX_LENGTH + 1)],
    ids=["empty", "blank", "trailing-colon", "bad-percent", "angle-bracket", "length-513"],
)
def test_cli_refuses_malformed_thread_ids_without_calling_gh(tmp_path, capsys, thread_id):
    def never_called(repo):
        raise AssertionError("gh must not be reached for a malformed thread id")

    code = main(
        ["walk", "--repo", "o/r", "--select", "ready-for-agent", "--count", "1", "--dry-run"],
        environ={"T3CODE_THREAD_ID": thread_id},
        gh_factory=never_called,
        lock_dir=tmp_path,
    )

    err = capsys.readouterr().err
    assert code == 2
    assert "T3CODE_THREAD_ID" in err
    assert "the calling thread's own id" in err
    assert "a caller with none stops and reports" in err


def test_walk_claims_with_a_colon_percent_thread_id_and_owner_parses(tmp_path):
    gh = FakeGitHub([make_item(1)])

    result = run_walk(gh, tmp_path, thread=COLON_PERCENT_ID)

    assert [row["number"] for row in result["claimed"]] == [1]
    bodies = [body for _, body in gh.comments_by_number[1]]
    assert bodies == [claim_comment(COLON_PERCENT_ID, CLAIMED_AT)]
    assert claim_owner(bodies[0]) == COLON_PERCENT_ID


@pytest.mark.parametrize(
    "thread_id",
    [SUBAGENT_ID, DELEGATED_ID, COLON_PERCENT_ID, MAX_LENGTH_ID],
    ids=["subagent", "delegated-task-129", "colon-percent", "length-512"],
)
def test_release_own_matches_colon_percent_and_long_thread_ids_exactly(tmp_path, thread_id):
    gh = FakeGitHub(
        [
            make_item(12, labels=("ready-for-agent", CLAIM_LABEL)),
            make_item(13, labels=("ready-for-agent", CLAIM_LABEL)),
        ]
    )
    other = claim_comment_for("thread:subagent:other", 13)
    gh.comments_by_number[12] = [claim_comment_for(thread_id, 12)]
    gh.comments_by_number[13] = [other]

    lines = release_own(
        gh,
        thread_id=thread_id,
        issues=(12, 13),
        prs=(),
        lock_path=tmp_path / "claim.lock",
        poll_seconds=0.01,
    )

    assert lines == ["released #12", "kept #13: no claim comment from this thread"]
    assert gh.writes() == [("delete_comment", 5012), ("remove_label", 12)]
    assert CLAIM_LABEL not in gh.items[12].labels
    assert gh.comments_by_number[12] == []
    assert CLAIM_LABEL in gh.items[13].labels
    assert gh.comments_by_number[13] == [other]


def test_release_own_does_not_release_another_thread_with_a_prefix_id(tmp_path):
    gh = FakeGitHub([make_item(12, labels=("ready-for-agent", CLAIM_LABEL))])
    gh.comments_by_number[12] = [claim_comment_for("thread:subagent:abcdef", 12)]

    lines = release_own(
        gh,
        thread_id="thread:subagent:abc",
        issues=(12,),
        prs=(),
        lock_path=tmp_path / "claim.lock",
        poll_seconds=0.01,
    )

    assert lines == ["kept #12: no claim comment from this thread"]
    assert gh.writes() == []
    assert CLAIM_LABEL in gh.items[12].labels


def test_release_named_removes_a_named_claim_owned_by_a_colon_percent_thread(tmp_path):
    gh = FakeGitHub(
        [
            make_item(12, labels=("ready-for-agent", CLAIM_LABEL)),
            make_item(13, labels=("ready-for-agent", CLAIM_LABEL)),
        ]
    )
    other = claim_comment_for(COLON_PERCENT_ID, 13)
    gh.comments_by_number[12] = [claim_comment_for(DELEGATED_ID, 12)]
    gh.comments_by_number[13] = [other]

    lines = release_named(gh, request="issues:12", lock_path=tmp_path / "claim.lock")

    assert lines == ["released #12 (issue)"]
    assert 12 not in gh.claimed_numbers()
    assert 13 in gh.claimed_numbers()
    assert gh.comments_by_number[12] == []
    assert gh.comments_by_number[13] == [other]


def test_release_named_all_removes_colon_percent_and_long_claim_markers(tmp_path):
    owners = [SUBAGENT_ID, DELEGATED_ID, COLON_PERCENT_ID, MAX_LENGTH_ID]
    gh = FakeGitHub(
        [make_item(number, labels=("ready-for-agent", CLAIM_LABEL)) for number in (1, 2, 3, 4)]
    )
    for number, owner in zip((1, 2, 3, 4), owners):
        gh.comments_by_number[number] = [claim_comment_for(owner, number)]
        assert claim_owner(gh.comments_by_number[number][0][1]) == owner

    lines = release_named(gh, request="all", lock_path=tmp_path / "claim.lock")

    assert lines == [f"released #{number} (issue)" for number in (1, 2, 3, 4)]
    assert gh.claimed_numbers() == set()
    assert all(gh.comments_by_number[number] == [] for number in (1, 2, 3, 4))
