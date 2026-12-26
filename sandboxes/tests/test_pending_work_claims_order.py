"""Selection order for the pending-work claim helper: newest default, oldest FIFO, and CLI refusal."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path

import pytest

from scripts.pending_work_claims import CLAIM_LABEL, Item, UsageError, main, walk

BASE = datetime(2026, 12, 25, 9, 0, tzinfo=timezone.utc)
CLAIMED_AT = datetime(2026, 12, 25, 10, 0, tzinfo=timezone.utc)


def make_item(number: int, *, minutes: int = 0, labels: tuple[str, ...] = ("ready-for-agent",)) -> Item:
    return Item(
        number=number,
        kind="issue",
        title=f"item {number}",
        body="",
        labels=frozenset(labels),
        created_at=BASE + timedelta(minutes=minutes),
        url=f"https://github.test/o/r/issues/{number}",
        state="open",
    )


class FakeGitHub:
    def __init__(self, items: list[Item]):
        self.items = {item.number: item for item in items}
        self.events: list[tuple] = []
        self.open_reads = 0
        self.comments: dict[int, list[str]] = {item.number: [] for item in items}
        self._next_id = 1000

    def open_items(self) -> list[Item]:
        self.open_reads += 1
        return list(self.items.values())

    def add_label(self, number: int, label: str) -> None:
        self.events.append(("add_label", number))
        self.items[number] = replace(self.items[number], labels=self.items[number].labels | {label})

    def post_comment(self, number: int, body: str) -> int:
        self._next_id += 1
        self.events.append(("post_comment", number))
        self.comments[number].append(body)
        return self._next_id

    def writes(self) -> list[tuple]:
        return self.events

    def claimed_numbers(self) -> set[int]:
        return {number for number, item in self.items.items() if CLAIM_LABEL in item.labels}


def run_walk(gh: FakeGitHub, tmp_path: Path, **kwargs):
    return walk(
        gh,
        thread_id="t-me",
        select="ready-for-agent",
        count=kwargs.pop("count", 1),
        claimed_at=CLAIMED_AT,
        lock_path=tmp_path / "claim.lock",
        poll_seconds=0.01,
        **kwargs,
    )


def test_walk_defaults_to_newest_and_oldest_order_selects_oldest_first(tmp_path):
    gh = FakeGitHub([make_item(1, minutes=0), make_item(2, minutes=1), make_item(3, minutes=2), make_item(4, minutes=3)])

    newest = run_walk(gh, tmp_path, count=2, dry_run=True)
    oldest = run_walk(gh, tmp_path, count=2, order="oldest", dry_run=True)

    assert [row["number"] for row in newest["claimed"]] == [4, 3]
    assert newest["order"] == "newest"
    assert [row["number"] for row in oldest["claimed"]] == [1, 2]
    assert oldest["order"] == "oldest"
    assert gh.writes() == []


def test_oldest_order_skips_held_items_and_claims_in_fifo_order(tmp_path):
    gh = FakeGitHub(
        [
            make_item(1, minutes=0),
            make_item(2, minutes=1, labels=("ready-for-agent", CLAIM_LABEL)),
            make_item(3, minutes=2),
            make_item(4, minutes=3),
        ]
    )

    result = run_walk(gh, tmp_path, count=2, order="oldest")

    assert [row["number"] for row in result["claimed"]] == [1, 3]
    assert result["held"] == [2]
    assert gh.claimed_numbers() == {1, 2, 3}
    assert gh.writes() == [("add_label", 1), ("post_comment", 1), ("add_label", 3), ("post_comment", 3)]


def test_walk_refuses_an_unknown_order_before_reading_items(tmp_path):
    gh = FakeGitHub([make_item(1)])

    with pytest.raises(UsageError, match="--order"):
        run_walk(gh, tmp_path, order="sideways")

    assert gh.open_reads == 0
    assert gh.writes() == []


def test_cli_walk_defaults_to_newest_and_accepts_oldest_order(tmp_path, capsys):
    def cli(*extra: str) -> tuple[int, dict, FakeGitHub]:
        gh = FakeGitHub([make_item(1, minutes=0), make_item(2, minutes=1), make_item(3, minutes=2), make_item(4, minutes=3)])
        args = ["walk", "--repo", "o/r", "--select", "ready-for-agent", "--count", "2", *extra]
        code = main(
            args,
            environ={"T3CODE_THREAD_ID": "t-cli"},
            gh_factory=lambda _repo: gh,
            lock_dir=tmp_path,
        )
        return code, json.loads(capsys.readouterr().out), gh

    code, newest, newest_gh = cli()
    assert code == 0
    assert newest["order"] == "newest"
    assert [row["number"] for row in newest["claimed"]] == [4, 3]
    assert newest_gh.claimed_numbers() == {4, 3}

    code, oldest, oldest_gh = cli("--order", "oldest")
    assert code == 0
    assert oldest["order"] == "oldest"
    assert [row["number"] for row in oldest["claimed"]] == [1, 2]
    assert oldest_gh.claimed_numbers() == {1, 2}


def test_cli_refuses_an_invalid_order_without_writing(tmp_path):
    gh = FakeGitHub([make_item(1)])

    with pytest.raises(SystemExit) as exit_info:
        main(
            ["walk", "--repo", "o/r", "--select", "ready-for-agent", "--order", "sideways"],
            environ={"T3CODE_THREAD_ID": "t-cli"},
            gh_factory=lambda _repo: gh,
            lock_dir=tmp_path,
        )

    assert exit_info.value.code == 2
    assert gh.open_reads == 0
    assert gh.writes() == []
