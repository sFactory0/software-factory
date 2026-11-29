"""Operator refresh clears a Codex Sandbox Claim only when its sandbox is verifiably gone."""

from datetime import datetime, timedelta, timezone
import json
from unittest.mock import MagicMock, patch

import modal
import pytest

from sandbox import codex_profiles
from sandbox._provider_profiles import RESERVATION_GRACE, owner_state
from sandbox.codex_profiles import OWNER


def _write_owner(volume, record):
    volume.files[OWNER] = json.dumps(record).encode()


def _sandbox(tags, exit_code):
    sandbox = MagicMock()
    sandbox.get_tags.return_value = tags
    sandbox.poll.return_value = exit_code
    return sandbox


def _reserve(pool):
    assert pool.op("reserve_sandbox", name="ghost", app="repo")["label"] == "A"
    return pool.volume()


def test_refresh_keeps_claim_while_owner_sandbox_runs(pool):
    volume = _reserve(pool)
    with patch("modal.Sandbox.from_name", return_value=_sandbox({"codex_attempt": "ghost"}, None)):
        result = pool.op("refresh_owner", label="A")
    assert result == {"label": "A", "result": "in_use", "owner": "ghost"}
    assert json.loads(volume.files[OWNER])["name"] == "ghost"


def test_refresh_clears_claim_when_owner_sandbox_has_terminated(pool):
    volume = _reserve(pool)
    with patch("modal.Sandbox.from_name", return_value=_sandbox({"codex_attempt": "ghost"}, 0)):
        result = pool.op("refresh_owner", label="A")
    assert result == {"label": "A", "result": "cleared", "owner": "ghost"}
    assert OWNER not in volume.files
    assert pool.op("status")["profiles"][0]["state"] == "available"


def test_refresh_keeps_fresh_reservation_whose_sandbox_is_not_created_yet(pool):
    volume = _reserve(pool)
    with patch("modal.Sandbox.from_name", side_effect=modal.exception.NotFoundError("missing")):
        result = pool.op("refresh_owner", label="A")
    assert result == {"label": "A", "result": "reserving", "owner": "ghost"}
    assert OWNER in volume.files


def test_refresh_clears_reservation_that_outlived_its_grace_window(pool):
    volume = pool.volume()
    stale = datetime.now(timezone.utc) - timedelta(hours=2)
    _write_owner(volume, {"name": "ghost", "app": "repo", "id": None, "reserved_at": stale.isoformat()})
    with patch("modal.Sandbox.from_name", side_effect=modal.exception.NotFoundError("missing")):
        result = pool.op("refresh_owner", label="A")
    assert result == {"label": "A", "result": "cleared", "owner": "ghost"}
    assert OWNER not in volume.files


def test_refresh_clears_legacy_record_without_reservation_stamp(pool):
    volume = pool.volume()
    _write_owner(volume, {"name": "software-factory-0ccc756f", "app": "software-factory", "id": None})
    with patch("modal.Sandbox.from_name", side_effect=modal.exception.NotFoundError("missing")):
        result = pool.op("refresh_owner", label="A")
    assert result["result"] == "cleared"
    assert OWNER not in volume.files


def test_refresh_clears_record_whose_sandbox_id_no_longer_resolves(pool):
    volume = pool.volume()
    _write_owner(volume, {"name": "ghost", "app": "repo", "id": "sb-gone"})
    with patch("modal.Sandbox.from_id", side_effect=modal.exception.NotFoundError("missing")):
        result = pool.op("refresh_owner", label="A")
    assert result["result"] == "cleared"
    assert OWNER not in volume.files


def test_refresh_keeps_record_whose_sandbox_tags_do_not_match(pool):
    volume = pool.volume()
    _write_owner(volume, {"name": "ghost", "app": "repo", "id": None})
    with patch("modal.Sandbox.from_name", return_value=_sandbox({}, 0)):
        result = pool.op("refresh_owner", label="A")
    assert result == {"label": "A", "result": "unknown", "owner": "ghost"}
    assert OWNER in volume.files


def test_refresh_ignores_a_claude_tagged_sandbox_with_the_same_name(pool):
    volume = pool.volume()
    _write_owner(volume, {"name": "ghost", "app": "repo", "id": None})
    with patch("modal.Sandbox.from_name", return_value=_sandbox({"claude_attempt": "ghost"}, 0)):
        result = pool.op("refresh_owner", label="A")
    assert result == {"label": "A", "result": "unknown", "owner": "ghost"}
    assert OWNER in volume.files


def test_refresh_keeps_record_when_modal_lookup_fails_transiently(pool):
    volume = pool.volume()
    _write_owner(volume, {"name": "ghost", "app": "repo", "id": None})
    with patch("modal.Sandbox.from_name", side_effect=modal.exception.Error("offline")):
        result = pool.op("refresh_owner", label="A")
    assert result == {"label": "A", "result": "unknown", "owner": "ghost"}
    assert OWNER in volume.files


def test_refresh_reports_free_profile_without_touching_volume(pool):
    volume = pool.volume()
    with patch("modal.Sandbox.from_name") as lookup:
        assert pool.op("refresh_owner", label="A") == {"label": "A", "result": "free", "owner": None}
    lookup.assert_not_called()
    assert OWNER not in volume.files


def test_refresh_is_limited_to_sandbox_profiles_a_and_c(pool):
    pool.volume("B")
    with pytest.raises(ValueError, match="A and C"):
        pool.op("refresh_owner", label="B")


def test_refresh_waits_for_an_active_login_on_the_same_profile(pool):
    pool.op("start", label="C")
    with pytest.raises(ValueError, match="in progress"):
        pool.op("refresh_owner", label="C")


@pytest.mark.parametrize(
    "age, result",
    [(timedelta(minutes=4), "reserving"), (timedelta(minutes=6), "cleared")],
    ids=["inside-the-five-minute-grace", "past-the-five-minute-grace"],
)
def test_refresh_protects_a_missing_sandbox_reservation_for_five_minutes(pool, age, result):
    volume = pool.volume()
    stamp = (datetime.now(timezone.utc) - age).isoformat()
    _write_owner(volume, {"name": "ghost", "app": "repo", "id": None, "reserved_at": stamp})
    with patch("modal.Sandbox.from_name", side_effect=modal.exception.NotFoundError("missing")):
        assert pool.op("refresh_owner", label="A")["result"] == result
    assert (OWNER in volume.files) == (result == "reserving")


def test_a_stuck_codex_claim_is_visible_and_recoverable_from_the_dashboard(pool, monkeypatch):
    """The state a failed launch used to leave behind: seen as reserving, then stale, then cleared by refresh."""
    monkeypatch.setattr(
        codex_profiles, "_owner_state",
        lambda volume, client, **kw: owner_state(volume, client, OWNER, provider="codex", **kw),
    )
    volume = pool.volume()
    reserved = datetime.now(timezone.utc) - timedelta(minutes=2)
    _write_owner(volume, {"name": "ghost", "app": "repo", "id": None, "reserved_at": reserved.isoformat()})
    with patch("modal.Sandbox.from_name", side_effect=modal.exception.NotFoundError("missing")):
        row = pool.op("status")["profiles"][0]
        assert (row["state"], row["owner"]) == ("reserving", "ghost")
        assert datetime.fromisoformat(row["clearable_at"]) == reserved + RESERVATION_GRACE
        assert pool.op("reserve_sandbox", name="next", app="repo")["label"] == "C"
        assert pool.op("refresh_owner", label="A")["result"] == "reserving"
        assert OWNER in volume.files

        _write_owner(volume, {"name": "ghost", "app": "repo", "id": None,
                              "reserved_at": (reserved - timedelta(minutes=10)).isoformat()})
        row = pool.op("status")["profiles"][0]
        assert (row["state"], row["owner"], row["clearable_at"]) == ("stale", "ghost", None)
        assert pool.op("refresh_owner", label="A") == {"label": "A", "result": "cleared", "owner": "ghost"}
        assert pool.op("status")["profiles"][0]["state"] == "available"
