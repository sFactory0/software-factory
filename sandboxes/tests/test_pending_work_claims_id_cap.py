"""`claim-ids --max-ids`: scoped targeted-ID cap refusal before the lock and writes.

The default claim-ids behavior stays uncapped so list-operator-decisions keeps its accepted >4 chunking.
"""

from __future__ import annotations

import pytest

from scripts.pending_work_claims import UsageError, claim_ids, main
from test_pending_work_claims import CLAIMED_AT, FakeGitHub, make_item


def run_claim_ids(gh: FakeGitHub, tmp_path, *, ids, select="open", max_ids=None):
    return claim_ids(
        gh,
        thread_id="t-me",
        select=select,
        ids=ids,
        max_ids=max_ids,
        claimed_at=CLAIMED_AT,
        lock_path=tmp_path / "claim.lock",
        poll_seconds=0.01,
    )


def test_claim_ids_max_ids_refuses_more_than_cap_before_lock_or_writes(tmp_path):
    gh = FakeGitHub([make_item(number) for number in (1, 2, 3, 4, 5)])
    with pytest.raises(UsageError, match="at most 4"):
        run_claim_ids(gh, tmp_path, ids=(1, 2, 3, 4, 5), max_ids=4)
    assert not (tmp_path / "claim.lock").exists()
    assert gh.writes() == []
    assert gh.claimed_numbers() == set()


@pytest.mark.parametrize("max_ids", (0, -1))
def test_claim_ids_max_ids_must_be_positive(tmp_path, max_ids):
    gh = FakeGitHub([make_item(1)])
    with pytest.raises(UsageError, match="--max-ids must be a positive integer"):
        run_claim_ids(gh, tmp_path, ids=(1,), max_ids=max_ids)
    assert not (tmp_path / "claim.lock").exists()
    assert gh.writes() == []


def test_claim_ids_max_ids_accepts_exactly_the_cap(tmp_path):
    gh = FakeGitHub([make_item(number) for number in (1, 2, 3, 4)])
    result = run_claim_ids(gh, tmp_path, ids=(1, 2, 3, 4), max_ids=4)
    assert [row["number"] for row in result["claimed"]] == [1, 2, 3, 4]
    assert result["refused"] == [] and result["failed"] == []
    assert gh.claimed_numbers() == {1, 2, 3, 4}


def test_claim_ids_without_max_ids_keeps_accepting_more_than_four(tmp_path):
    gh = FakeGitHub([make_item(number) for number in (1, 2, 3, 4, 5)])
    result = run_claim_ids(gh, tmp_path, ids=(1, 2, 3, 4, 5))
    assert [row["number"] for row in result["claimed"]] == [1, 2, 3, 4, 5]
    assert result["refused"] == [] and result["failed"] == []
    assert gh.claimed_numbers() == {1, 2, 3, 4, 5}


def test_cli_claim_ids_max_ids_refuses_over_cap_with_exit_two_and_zero_writes(tmp_path, capsys):
    def never_called(_repo):
        raise AssertionError("gh must not be called for an over-cap targeted request")

    code = main(
        ["claim-ids", "--repo", "o/r", "--select", "open", "--ids", "1,2,3,4,5", "--max-ids", "4"],
        environ={"T3CODE_THREAD_ID": "t-cli"},
        gh_factory=never_called,
        lock_dir=tmp_path,
    )

    captured = capsys.readouterr()
    assert code == 2
    assert captured.out == ""
    assert "at most 4 IDs" in captured.err
    assert not (tmp_path / "pending-work-claim.lock").exists()


def test_cli_claim_ids_without_max_ids_claims_more_than_four(tmp_path, capsys):
    gh = FakeGitHub([make_item(number) for number in (1, 2, 3, 4, 5)])

    code = main(
        ["claim-ids", "--repo", "o/r", "--select", "open", "--ids", "1,2,3,4,5"],
        environ={"T3CODE_THREAD_ID": "t-cli"},
        gh_factory=lambda _repo: gh,
        lock_dir=tmp_path,
    )

    assert code == 0
    assert capsys.readouterr().err == ""
    assert gh.claimed_numbers() == {1, 2, 3, 4, 5}
