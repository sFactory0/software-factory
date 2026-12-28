"""Exercise state-authority dispatch, policy, errors, and overlapping requests together."""

from datetime import timedelta
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from quota_support import NOW, lease_kinds, sign_in_ids
from sandbox.apps._store import set_default_store
from sandbox.quotas import _runner, _routes, _state
from sandbox.quotas._models import QuotaError
from sandbox.web import create_app

pytestmark = pytest.mark.slow_sandbox

CARD = "card-codex"  # A stand-in Provider Account id: reservations are keyed by the card, whatever its id.


def test_check_only_does_not_send_prompts(store, accounts):
    run = store.claim_quota_run("check")
    result = _runner.execute_refresh(store, run)
    accounts.ping.assert_not_called()
    assert result.last_run.status == "ok"
    assert {row.display_name for row in result.profiles} == {"custom", "Work"}
    assert all(row.action == "check_only" for row in result.profiles)


def test_serialized_claim_and_durable_ping_cooldown(store, accounts):
    run = store.claim_quota_run("manual")
    assert store.claim_quota_run("cron") is None
    result = _runner.execute_refresh(store, run)
    assert accounts.ping.call_count == 2
    assert all(row.last_ping_attempt_at == NOW for row in result.profiles)
    _runner.execute_refresh(store, store.claim_quota_run("manual"))
    assert accounts.ping.call_count == 2  # Full quota rounded to 100 must not trigger duplicate prompts.


def test_failed_numbers_are_logged_and_never_pinged(store, accounts):
    accounts.fetch_numbers.side_effect = QuotaError("Weekly quota unavailable")
    result = _runner.execute_refresh(store, store.claim_quota_run("manual"))
    accounts.ping.assert_not_called()
    assert result.last_run.status == "error"
    assert result.profiles[0].quota is None
    assert result.history[0].profiles[0].error == "Weekly quota unavailable"


def test_failed_ping_is_not_retried_in_same_window(store, accounts):
    accounts.ping.side_effect = QuotaError("Dummy request timed out")
    _runner.execute_refresh(store, store.claim_quota_run("manual"))
    _runner.execute_refresh(store, store.claim_quota_run("manual"))
    assert accounts.ping.call_count == 2


def test_lease_recovery_preserves_recent_history_and_fencing(store):
    old = store.claim_quota_run("manual")
    monkeypatch_time = NOW + timedelta(minutes=13)
    with patch.object(_state, "utc_now", return_value=monkeypatch_time):
        fresh = store.claim_quota_run("manual")
        assert fresh.id != old.id
        with pytest.raises(ValueError):
            store.reserve_quota_ping(old.id, "codex", CARD)
        with pytest.raises(ValueError):
            store.finish_quota_run(old)
        store.finish_quota_run(fresh)
        for _ in range(25):
            store.finish_quota_run(store.claim_quota_run("check"))
    assert len(store.get_quota_state().history) == 27


def test_api_auth_dispatch_and_overlap(store, monkeypatch):
    monkeypatch.setenv("WEB_UI_USERNAME", "admin")
    monkeypatch.setenv("WEB_UI_PASSWORD", "password")
    dispatch = MagicMock()
    monkeypatch.setattr(_routes, "_dispatch", dispatch)
    set_default_store(store)
    try:
        with TestClient(create_app()) as client:
            assert client.get("/api/quotas").status_code == 401
            client.auth = ("admin", "password")
            assert client.post("/api/quotas/refresh", json={"source": "check"}).status_code == 202
            assert client.post("/api/quotas/refresh", json={"source": "manual"}).status_code == 409
            assert client.get("/api/quotas").json()["active_run"]["source"] == "check"
            dispatch.assert_called_once()
    finally:
        set_default_store(None)


def test_a_provider_with_no_card_is_skipped_and_the_skip_is_logged(store, accounts, caplog):
    with caplog.at_level("INFO", logger="sandbox.quotas._runner"):
        result = _runner.execute_refresh(store, store.claim_quota_run("check"))
    assert {row.display_name for row in result.profiles} == {"custom", "Work"}
    assert [row.provider for row in result.profiles] == ["antigravity", "codex"]
    assert "Quota Refresher skipped Claude: no Provider Account is added" in caplog.text


def test_a_skipped_card_keeps_its_last_observation_dated_by_checked_at(store, signs, accounts):
    _runner.execute_refresh(store, store.claim_quota_run("check"))
    before = next(row for row in store.get_quota_state().profiles if row.provider == "codex")
    codex_card = before.profile
    sandbox_lease = signs.lease("codex", consumer_kind="modal_sandbox", consumer_label="Sandbox A",
                                selection=sign_in_ids(signs, codex_card)[0], ttl_seconds=3600)
    state = _runner.execute_refresh(store, store.claim_quota_run("check"))
    skipped = next(row for row in state.profiles if row.provider == "codex")
    assert (skipped.action, skipped.skip_reason, skipped.error) == ("skipped", "all_in_use", None)
    assert skipped.quota == before.quota and skipped.checked_at == NOW
    assert state.last_run.status == "ok"  # The Antigravity card was checked; only the Codex card waited.
    assert lease_kinds(signs, sign_in_ids(signs, codex_card)[0], codex_card) == [("modal_sandbox", "active")]
    sandbox_lease.release()
