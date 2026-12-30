"""Pagination and REST field mapping for `GhClient.open_items` and `GhClient.items_with_claim`."""

from __future__ import annotations

import json
import subprocess

import pytest

from scripts.pending_work_claims import GhError
from scripts.pending_work_claims.github import GhClient


def _completed(command: list[str], *, stdout: str = "", stderr: str = "", returncode: int = 0):
    return subprocess.CompletedProcess(command, returncode, stdout=stdout, stderr=stderr)


def _issue_row(number: int, *, labels: tuple[str, ...] = (), is_pr: bool = False) -> dict:
    row = {
        "number": number,
        "title": f"item {number}",
        "body": f"body {number}",
        "labels": [{"name": name} for name in labels],
        "created_at": "2026-12-30T00:00:00Z",
        "html_url": f"https://github.test/o/r/{'pull' if is_pr else 'issues'}/{number}",
        "state": "open",
    }
    if is_pr:
        row["pull_request"] = {"url": f"https://api.github.test/repos/o/r/pulls/{number}"}
    return row


def _pr_row(number: int, *, base: str | None = "main", draft: bool = False) -> dict:
    return {
        "number": number,
        "title": f"pr {number}",
        "body": f"pr body {number}",
        "labels": [{"name": "ready-for-agent"}],
        "created_at": "2026-12-30T01:00:00Z",
        "html_url": f"https://github.test/o/r/pull/{number}",
        "state": "open",
        "base": None if base is None else {"ref": base},
        "draft": draft,
    }


def _pages(rows: list[dict], size: int = 100) -> list[list[dict]]:
    return [rows[index : index + size] for index in range(0, len(rows), size)]


def test_open_items_paginates_issues_and_pulls_and_excludes_pr_rows(monkeypatch):
    issue_rows = [_issue_row(number) for number in range(1, 1051)]
    # GitHub REST /issues mixes PR rows into issue pages; open_items must skip them.
    pr_rows_in_issues = [_issue_row(number, is_pr=True) for number in range(2001, 2051)]
    pr_rows = [_pr_row(number, base=None if number == 2001 else "main", draft=(number == 2002)) for number in range(2001, 3021)]
    calls: list[list[str]] = []
    expected_issues = [
        "gh", "api", "-X", "GET", "--paginate", "--slurp", "repos/o/r/issues?state=open&per_page=100",
    ]
    expected_pulls = [
        "gh", "api", "-X", "GET", "--paginate", "--slurp", "repos/o/r/pulls?state=open&per_page=100",
    ]

    def fake_run(command, **kwargs):
        calls.append(list(command))
        if command == expected_issues:
            return _completed(command, stdout=json.dumps(_pages(issue_rows + pr_rows_in_issues)))
        if command == expected_pulls:
            return _completed(command, stdout=json.dumps(_pages(pr_rows)))
        raise AssertionError(f"unexpected gh command: {command}")

    monkeypatch.setattr("scripts.pending_work_claims.github.subprocess.run", fake_run)
    items = GhClient("o/r").open_items()

    assert calls == [expected_issues, expected_pulls]
    issues = [item for item in items if item.kind == "issue"]
    prs = [item for item in items if item.kind == "pr"]
    assert len(issues) == 1050
    assert len(prs) == 1020
    assert {item.number for item in issues}.isdisjoint({item.number for item in prs})
    pr_by_number = {item.number: item for item in prs}
    assert pr_by_number[2001].base == ""
    assert pr_by_number[2001].is_draft is False
    assert pr_by_number[2002].base == "main"
    assert pr_by_number[2002].is_draft is True


def test_items_with_claim_paginates_and_maps_issue_and_pr_kinds(monkeypatch):
    issue_rows = [_issue_row(number, labels=("claimed",)) for number in range(1, 601)]
    pr_rows = [_issue_row(number, labels=("claimed",), is_pr=True) for number in range(601, 1051)]
    calls: list[list[str]] = []
    expected = [
        "gh",
        "api",
        "-X",
        "GET",
        "--paginate",
        "--slurp",
        "repos/o/r/issues?state=all&labels=claimed&per_page=100",
    ]

    def fake_run(command, **kwargs):
        calls.append(list(command))
        assert command == expected
        return _completed(command, stdout=json.dumps(_pages(issue_rows + pr_rows)))

    monkeypatch.setattr("scripts.pending_work_claims.github.subprocess.run", fake_run)
    items = GhClient("o/r").items_with_claim()

    assert calls == [expected]
    assert len(items) == 1050
    assert sum(1 for item in items if item.kind == "issue") == 600
    assert sum(1 for item in items if item.kind == "pr") == 450
    assert {item.number for item in items if item.kind == "pr"} == set(range(601, 1051))


@pytest.mark.parametrize("stdout", ["", "   \n", "[]", "null"])
def test_paginated_listings_return_empty_list_for_empty_or_null_output(monkeypatch, stdout):
    def fake_run(command, **kwargs):
        return _completed(command, stdout=stdout)

    monkeypatch.setattr("scripts.pending_work_claims.github.subprocess.run", fake_run)
    client = GhClient("o/r")

    assert client.open_items() == []
    assert client.items_with_claim() == []


def test_open_items_raises_gh_error_on_partial_failure(monkeypatch):
    def fake_run(command, **kwargs):
        if "issues?" in command[-1]:
            return _completed(command, stdout=json.dumps([[_issue_row(1)]]))
        return _completed(command, stderr="HTTP 502: Bad Gateway", returncode=1)

    monkeypatch.setattr("scripts.pending_work_claims.github.subprocess.run", fake_run)

    with pytest.raises(GhError, match="HTTP 502: Bad Gateway"):
        GhClient("o/r").open_items()


@pytest.mark.parametrize("method_name", ["open_items", "items_with_claim"])
def test_paginated_listings_raise_gh_error_on_nonzero_exit(monkeypatch, method_name):
    def fake_run(command, **kwargs):
        return _completed(command, stderr="rate limit exceeded", returncode=1)

    monkeypatch.setattr("scripts.pending_work_claims.github.subprocess.run", fake_run)

    with pytest.raises(GhError, match="rate limit exceeded"):
        getattr(GhClient("o/r"), method_name)()
