"""Behavior of the pending-work claim helper: selection, claims, releases, and the sandbox lock.

GitHub is replaced by an in-memory fake at the gh seam. Locks are real flock calls on real files,
and the race test runs two real threads that each open the lock file themselves.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone
import fcntl
import os
from pathlib import Path
import sys
import threading
import time

import pytest

from scripts.pending_work_claims import (
    CLAIM_LABEL,
    GhError,
    Item,
    LockBusy,
    Named,
    UsageError,
    claim_comment,
    claim_named,
    main,
    parse_release_arguments,
    release_named,
    release_own,
    run_with_merge_lock,
    walk,
)

pytestmark = pytest.mark.slow_sandbox

BASE = datetime(2026, 12, 25, 9, 0, tzinfo=timezone.utc)
CLAIMED_AT = datetime(2026, 12, 25, 10, 0, tzinfo=timezone.utc)


def make_item(
    number: int,
    *,
    kind: str = "issue",
    labels: tuple[str, ...] = ("ready-for-agent",),
    minutes: int = 0,
    body: str = "",
    state: str = "open",
    base: str = "main",
    draft: bool = False,
) -> Item:
    path = "pull" if kind == "pr" else "issues"
    return Item(
        number=number,
        kind=kind,
        title=f"item {number}",
        body=body,
        labels=frozenset(labels),
        created_at=BASE + timedelta(minutes=minutes),
        url=f"https://github.test/o/r/{path}/{number}",
        state=state,
        base=base,
        is_draft=draft,
    )


class FakeGitHub:
    """In-memory GitHub with the GhClient methods. Every write is recorded in `events`, in order."""

    def __init__(
        self,
        items: list[Item],
        *,
        list_delay: float = 0.0,
        failing_comments: frozenset[int] = frozenset(),
        comment_errors: dict[int, Exception] | None = None,
        label_errors: dict[int, Exception] | None = None,
        remove_label_errors: dict[int, Exception] | None = None,
    ):
        self.items = {item.number: item for item in items}
        self.comments_by_number: dict[int, list[tuple[int, str]]] = {item.number: [] for item in items}
        self.events: list[tuple] = []
        self.comment_reads: list[int] = []
        self.list_delay = list_delay
        self.comment_errors = dict(comment_errors or {})
        for number in failing_comments:
            self.comment_errors.setdefault(number, GhError("comment refused"))
        self.label_errors = dict(label_errors or {})
        self.remove_label_errors = dict(remove_label_errors or {})
        self._next_id = 1000
        self._lock = threading.Lock()

    def open_items(self) -> list[Item]:
        with self._lock:
            snapshot = [item for item in self.items.values() if item.state == "open"]
        time.sleep(self.list_delay)  # the gap between reading and claiming, where a racing run would act
        return snapshot

    def items_with_claim(self) -> list[Item]:
        with self._lock:
            return [item for item in self.items.values() if CLAIM_LABEL in item.labels]

    def get_item(self, number: int) -> Item | None:
        with self._lock:
            return self.items.get(number)

    def comments(self, number: int) -> list[tuple[int, str]]:
        with self._lock:
            self.comment_reads.append(number)
            self.events.append(("comments", number))
            return list(self.comments_by_number[number])

    def add_label(self, number: int, label: str) -> None:
        with self._lock:
            if number in self.label_errors:
                raise self.label_errors[number]
            self.events.append(("add_label", number))
            self._relabel(number, self.items[number].labels | {label})

    def remove_label(self, number: int, label: str) -> None:
        with self._lock:
            if number in self.remove_label_errors:
                raise self.remove_label_errors[number]
            self.events.append(("remove_label", number))
            self._relabel(number, self.items[number].labels - {label})

    def post_comment(self, number: int, body: str) -> int:
        with self._lock:
            if number in self.comment_errors:
                raise self.comment_errors[number]
            self._next_id += 1
            self.comments_by_number[number].append((self._next_id, body))
            self.events.append(("post_comment", number))
            return self._next_id

    def delete_comment(self, comment_id: int) -> None:
        with self._lock:
            for rows in self.comments_by_number.values():
                for row in rows:
                    if row[0] == comment_id:
                        rows.remove(row)
                        self.events.append(("delete_comment", comment_id))
                        return

    def _relabel(self, number: int, labels: frozenset[str] | set[str]) -> None:
        self.items[number] = replace(self.items[number], labels=frozenset(labels))

    def writes(self) -> list[tuple]:
        return [event for event in self.events if event[0] != "comments"]

    def claimed_numbers(self) -> set[int]:
        return {item.number for item in self.items.values() if CLAIM_LABEL in item.labels}


def claim_comment_for(thread: str, number: int) -> tuple[int, str]:
    return (5000 + number, claim_comment(thread, CLAIMED_AT))


def run_walk(gh: FakeGitHub, tmp_path: Path, *, thread: str = "t-me", select: str = "ready-for-agent", count: int | None = 1, **kwargs):
    return walk(
        gh,
        thread_id=thread,
        select=select,
        count=count,
        claimed_at=CLAIMED_AT,
        lock_path=tmp_path / "claim.lock",
        poll_seconds=0.01,
        **kwargs,
    )


def test_walk_claims_newest_free_items_and_skips_held_items_without_reading_them(tmp_path):
    gh = FakeGitHub(
        [
            make_item(1, minutes=0),
            make_item(2, minutes=1, labels=("ready-for-agent", CLAIM_LABEL)),
            make_item(3, minutes=2),
            make_item(4, minutes=3),
        ]
    )

    result = run_walk(gh, tmp_path, count=2)

    assert [row["number"] for row in result["claimed"]] == [4, 3]
    assert result["held"] == [2]
    assert gh.claimed_numbers() == {2, 3, 4}
    assert 2 not in gh.comment_reads, "a held item must be skipped by its label alone"
    for number in (3, 4):
        assert [body for _, body in gh.comments_by_number[number]] == [claim_comment("t-me", CLAIMED_AT)]


def test_open_selection_takes_the_newest_items_whatever_their_state_label(tmp_path):
    gh = FakeGitHub(
        [
            make_item(1, labels=("blocked",), minutes=1),
            make_item(2, labels=(), minutes=2),
            make_item(3, minutes=3),
            make_item(4, labels=("blocked", CLAIM_LABEL), minutes=4),
        ]
    )

    result = run_walk(gh, tmp_path, select="open", count=2)

    assert [row["number"] for row in result["claimed"]] == [3, 2]
    assert result["held"] == [4]


@pytest.mark.parametrize("select", ["ready-for-agent", "open"])
def test_queue_selections_claim_any_extra_label_and_link_named_issues_and_prs(tmp_path, select):
    gh = FakeGitHub(
        [
            make_item(20, labels=("ready-for-agent", "documentation", CLAIM_LABEL), minutes=9),
            make_item(21, labels=("ready-for-agent", "documentation"), minutes=8),
            make_item(50, kind="pr", minutes=5, body="Follows #21."),
        ]
    )

    result = run_walk(gh, tmp_path, select=select, count=3)

    assert [(row["number"], row["linked_issues"], row["linked_prs"]) for row in result["claimed"]] == [(21, [], [50])]
    assert result["held"] == [20], "a claimed issue holds the linked group it belongs to"
    assert gh.claimed_numbers() == {20, 21, 50}


@pytest.mark.parametrize("select", ["needs-operator-action", "waiting-for-deployment", "approved-action-pending", "sideways"])
def test_walk_refuses_retired_or_unknown_selections_without_writing(tmp_path, select):
    gh = FakeGitHub([make_item(1, labels=("ready-for-agent", "waiting-for-deployment"))])

    with pytest.raises(UsageError, match="--select"):
        run_walk(gh, tmp_path, select=select, count=None)

    assert gh.writes() == []


def test_claim_labels_before_commenting_and_undoes_the_label_when_the_comment_fails(tmp_path):
    gh = FakeGitHub([make_item(10, minutes=5)], failing_comments=frozenset({10}))

    result = run_walk(gh, tmp_path, count=1)

    assert result["claimed"] == []
    assert [row["number"] for row in result["failed"]] == [10]
    assert gh.writes() == [("add_label", 10), ("remove_label", 10)], "label first, then rollback"
    assert gh.items[10].labels == frozenset({"ready-for-agent"})


def test_pull_request_claims_its_linked_issue_and_is_held_when_that_issue_is_claimed(tmp_path):
    gh = FakeGitHub(
        [
            make_item(20, kind="issue", minutes=0),
            make_item(21, kind="issue", minutes=0, labels=("ready-for-agent", CLAIM_LABEL)),
            make_item(50, kind="pr", minutes=5, body="Refs #20."),
            make_item(51, kind="pr", minutes=6, body="Refs #21"),
            make_item(60, kind="issue", minutes=1),
        ]
    )

    result = run_walk(gh, tmp_path, count=2)

    assert [row["number"] for row in result["claimed"]] == [50, 60]
    assert result["claimed"][0]["linked_issues"] == [20]
    assert result["claimed"][0]["linked_prs"] == []
    assert sorted(result["held"]) == [21, 51], "a PR whose linked issue is claimed is held as a whole"
    assert {20, 50, 60} <= gh.claimed_numbers()
    assert 51 not in gh.claimed_numbers()


def test_concurrent_walks_never_claim_the_same_item(tmp_path):
    gh = FakeGitHub(
        [make_item(1, minutes=0), make_item(2, minutes=1), make_item(3, minutes=2)],
        list_delay=0.1,
    )
    outcomes: dict[str, dict] = {}

    def run(thread: str) -> None:
        outcomes[thread] = run_walk(gh, tmp_path, thread=thread, count=1)

    workers = [threading.Thread(target=run, args=(name,)) for name in ("t-a", "t-b")]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(timeout=30)

    claimed_by = [row["number"] for thread in outcomes.values() for row in thread["claimed"]]
    assert sorted(claimed_by) == [2, 3], "two runs with count 1 take the two newest distinct items"
    for number in (2, 3):
        owners = [body for _, body in gh.comments_by_number[number]]
        assert len(owners) == 1, f"item {number} carries exactly one claim comment"


def test_busy_claim_lock_refuses_after_the_wait_and_writes_nothing(tmp_path):
    gh = FakeGitHub([make_item(7, minutes=0)])
    holder = os.open(tmp_path / "claim.lock", os.O_RDWR | os.O_CREAT, 0o600)
    fcntl.flock(holder, fcntl.LOCK_EX)
    try:
        with pytest.raises(LockBusy):
            run_walk(gh, tmp_path, wait_seconds=0.05)
    finally:
        os.close(holder)

    assert gh.writes() == []


def test_release_own_deletes_its_claim_comment_before_its_label(tmp_path):
    gh = FakeGitHub([make_item(12, labels=("ready-for-agent", CLAIM_LABEL))])
    gh.comments_by_number[12] = [claim_comment_for("t-me", 12)]

    lines = release_own(gh, thread_id="t-me", issues=(12,), prs=(), lock_path=tmp_path / "claim.lock", poll_seconds=0.01)

    assert lines == ["released #12"]
    assert gh.writes() == [("delete_comment", 5012), ("remove_label", 12)]
    assert CLAIM_LABEL not in gh.items[12].labels
    assert gh.comments_by_number[12] == []


def test_release_own_leaves_another_threads_claim_and_its_label_alone(tmp_path):
    gh = FakeGitHub([make_item(12, labels=("ready-for-agent", CLAIM_LABEL))])
    gh.comments_by_number[12] = [claim_comment_for("t-other", 12)]

    lines = release_own(gh, thread_id="t-me", issues=(12,), prs=(), lock_path=tmp_path / "claim.lock", poll_seconds=0.01)

    assert lines == ["kept #12: no claim comment from this thread"]
    assert gh.writes() == []
    assert CLAIM_LABEL in gh.items[12].labels


def test_release_named_refuses_a_type_mismatch_without_changing_anything(tmp_path):
    gh = FakeGitHub(
        [
            make_item(12, labels=("ready-for-agent", CLAIM_LABEL)),
            make_item(40, kind="pr", labels=("ready-for-agent", CLAIM_LABEL)),
        ]
    )

    with pytest.raises(UsageError, match="#40 is a pull request, not an issue"):
        release_named(gh, request="issues:12,40", lock_path=tmp_path / "claim.lock")

    assert gh.writes() == []


def test_release_named_removes_named_claims_of_any_owner_and_reports_unclaimed_items(tmp_path):
    gh = FakeGitHub(
        [
            make_item(12, labels=("ready-for-agent", CLAIM_LABEL)),
            make_item(40, kind="pr", labels=("ready-for-agent", CLAIM_LABEL)),
            make_item(7),
        ]
    )
    gh.comments_by_number[12] = [claim_comment_for("t-running", 12)]
    gh.comments_by_number[40] = [claim_comment_for("t-done", 40)]

    lines = release_named(gh, request="issues: 12,7 prs:40", lock_path=tmp_path / "claim.lock")

    assert lines == ["released #12 (issue)", "not claimed #7", "released #40 (pr)"]
    assert gh.claimed_numbers() == set()
    assert gh.comments_by_number[12] == [] and gh.comments_by_number[40] == []


def test_release_all_releases_every_claim_whatever_its_owner(tmp_path):
    gh = FakeGitHub(
        [
            make_item(1, labels=("ready-for-agent", CLAIM_LABEL), state="closed"),
            make_item(2, labels=("ready-for-agent", CLAIM_LABEL)),
            make_item(3, kind="pr", labels=("ready-for-agent", CLAIM_LABEL)),
            make_item(4, labels=("ready-for-agent", CLAIM_LABEL)),
            make_item(5, labels=("ready-for-agent", CLAIM_LABEL)),
            make_item(6),
        ]
    )
    gh.comments_by_number[1] = [claim_comment_for("t-done", 1)]
    gh.comments_by_number[2] = [claim_comment_for("t-run", 2)]
    gh.comments_by_number[3] = [claim_comment_for("t-wait", 3)]
    gh.comments_by_number[5] = [claim_comment_for("t-gone", 5)]

    lines = release_named(gh, request="", lock_path=tmp_path / "claim.lock")

    assert lines == [
        "released #1 (issue)",
        "released #2 (issue)",
        "released #3 (pr)",
        "released #4 (issue)",
        "released #5 (issue)",
    ]
    assert gh.claimed_numbers() == set()
    assert all(gh.comments_by_number[number] == [] for number in (1, 2, 3, 5))


def test_release_all_with_no_claims_changes_nothing(tmp_path):
    gh = FakeGitHub([make_item(6)])

    assert release_named(gh, request="", lock_path=tmp_path / "claim.lock") == []
    assert gh.writes() == []


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("issues:12,37 prs:40", Named(issues=(12, 37), prs=(40,))),
        ("issues: 12,37 prs: 40", Named(issues=(12, 37), prs=(40,))),
        ("prs:40", Named(prs=(40,))),
        ("", Named(all=True)),
        ("   ", Named(all=True)),
    ],
)
def test_release_arguments_accept_typed_ids_and_all(text, expected):
    assert parse_release_arguments(text) == expected


@pytest.mark.parametrize(
    "text",
    ["all", "12", "all issues:1", "issues:12,37. prs:40", "issues:0", "issues:12 issues:13", "issues:12 prs:12", "issues:", "issues:12, 37"],
)
def test_release_arguments_refuse_bare_mixed_and_malformed_input(text):
    with pytest.raises(UsageError):
        parse_release_arguments(text)


def test_cli_release_named_no_args_releases_all(tmp_path, capsys):
    gh = FakeGitHub([make_item(1, labels=("ready-for-agent", CLAIM_LABEL)), make_item(2, kind="pr", labels=("ready-for-agent", CLAIM_LABEL))])
    gh.comments_by_number[1] = [claim_comment_for("t-a", 1)]
    gh.comments_by_number[2] = [claim_comment_for("t-b", 2)]
    code = main(["release-named", "--repo", "o/r"], environ={"T3CODE_THREAD_ID": "t-op"}, gh_factory=lambda _repo: gh, lock_dir=tmp_path)
    out = capsys.readouterr()
    assert code == 0 and out.err == ""
    assert out.out.splitlines() == ["released #1 (issue)", "released #2 (pr)"]
    assert gh.claimed_numbers() == set()


@pytest.mark.parametrize("bad_args", [["all"], [""], ["   "], ["issues:12", ""]])
def test_cli_release_named_rejects_invalid_and_blank_args_without_writing(tmp_path, capsys, bad_args):
    gh = FakeGitHub([make_item(1, labels=("ready-for-agent", CLAIM_LABEL))])
    gh.comments_by_number[1] = [claim_comment_for("t-a", 1)]
    code = main(["release-named", "--repo", "o/r", *bad_args], environ={"T3CODE_THREAD_ID": "t-op"}, gh_factory=lambda _repo: gh, lock_dir=tmp_path)
    out = capsys.readouterr()
    assert code == 2 and out.out == ""
    assert "Usage: $release-claims [issues:<n[,n...]> prs:<n[,n...]>]   (example: issues:12,37 prs:40)" in out.err
    assert gh.writes() == []


def test_commands_refuse_to_run_without_a_thread_id(tmp_path, capsys):
    def never_called(repo):
        raise AssertionError("gh must not be reached without a thread id")

    code = main(
        ["walk", "--repo", "o/r", "--select", "ready-for-agent"],
        environ={},
        gh_factory=never_called,
        lock_dir=tmp_path,
    )

    err = capsys.readouterr().err
    assert code == 2
    assert "T3CODE_THREAD_ID" in err
    assert "the calling thread's own id" in err
    assert "a caller with none stops and reports" in err


def test_dry_run_reports_the_selection_and_writes_nothing(tmp_path):
    gh = FakeGitHub([make_item(1, minutes=0), make_item(2, minutes=1)])

    result = run_walk(gh, tmp_path, count=1, dry_run=True)

    assert result["dry_run"] is True
    assert [row["number"] for row in result["claimed"]] == [2]
    assert gh.writes() == []
    assert not (tmp_path / "claim.lock").exists()


def test_claim_named_holds_a_claimed_item_and_claims_a_free_one(tmp_path):
    gh = FakeGitHub([make_item(12), make_item(13, labels=("ready-for-agent", CLAIM_LABEL))])

    lines = claim_named(
        gh,
        thread_id="t-me",
        issues=(12, 13),
        prs=(),
        claimed_at=CLAIMED_AT,
        lock_path=tmp_path / "claim.lock",
        poll_seconds=0.01,
    )

    assert lines == ["claimed #12", "held #13: already claimed"]
    assert gh.claimed_numbers() == {12, 13}


def test_merge_lock_wrapper_passes_the_command_exit_code_through(tmp_path):
    assert run_with_merge_lock([sys.executable, "-c", "raise SystemExit(3)"], lock_dir=tmp_path) == 3
    assert (tmp_path / "pending-work-merge.lock").read_bytes() == b"", "the lock file never holds data"
