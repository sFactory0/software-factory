"""Stored-state migration, the scheduled-run claim, and the quota routes that expose the policy."""

from datetime import timedelta
import json
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from quota_support import NOW, set_clock
from sandbox.apps._store import set_default_store
from sandbox.quotas import _routes
from sandbox.quotas._models import QuotaNotDue
from sandbox.quotas._policy import PROVIDER_TITLES, PingSettings, QuotaPolicy
from sandbox.web import create_app

pytestmark = pytest.mark.slow_sandbox


def write_raw(store, data):
    with store._tx() as conn:
        conn.execute("INSERT OR REPLACE INTO singletons (name, updated_at, data_json) VALUES ('quotas', ?, ?)",
                     (NOW.isoformat(), json.dumps(data)))


def pings(policy):
    return {name: getattr(policy.ping, name) for name in PROVIDER_TITLES}


def test_a_paused_legacy_refresher_starts_with_every_ping_setting_off(store):
    write_raw(store, {"enabled": False})
    policy = store.get_quota_state().policy
    assert pings(policy) == dict.fromkeys(PROVIDER_TITLES, False)
    assert (policy.interval_minutes, policy.no_ping.enabled) == (30, True)


@pytest.mark.parametrize("record", [{"enabled": True}, {}])
def test_an_enabled_or_unmarked_legacy_refresher_starts_with_every_ping_setting_on(store, record):
    write_raw(store, record)
    assert pings(store.get_quota_state().policy) == dict.fromkeys(PROVIDER_TITLES, True)


def test_an_existing_policy_wins_over_a_leftover_enabled_flag(store):
    write_raw(store, {"enabled": False, "policy": QuotaPolicy().model_dump()})
    assert pings(store.get_quota_state().policy) == dict.fromkeys(PROVIDER_TITLES, True)


def test_old_records_load_with_their_history_and_ignore_unknown_keys(store):
    write_raw(store, {
        "enabled": False, "mystery": {"anything": 1},
        "last_run": {"id": "r1", "source": "cron", "started_at": NOW.isoformat(), "finished_at": NOW.isoformat(), "status": "skipped_quiet_hours"},
        "history": [{"id": "r2", "source": "cron", "started_at": NOW.isoformat(), "status": "skipped_paused", "profiles": [
            {"provider": "codex", "profile": "B", "action": "quiet_hours"}]}],
        "settings_history": [{"changed_at": NOW.isoformat(), "enabled": False},
                             {"changed_at": (NOW - timedelta(hours=1)).isoformat(), "enabled": True}],
    })
    state = store.get_quota_state()
    assert [change.summary for change in state.settings_history] == ["Automatic Refresher turned off", "Automatic Refresher turned on"]
    assert state.last_run.status == "skipped_quiet_hours"
    assert (state.history[0].status, state.history[0].profiles[0].action) == ("skipped_paused", "quiet_hours")


def test_the_migration_is_stored_with_the_next_write_and_never_resurrects_the_old_switch(store):
    write_raw(store, {"enabled": False, "settings_history": [{"changed_at": NOW.isoformat(), "enabled": False}]})
    store.finish_quota_run(store.claim_quota_run("check"))
    with store._tx(read_only=True) as conn:
        stored = json.loads(conn.execute("SELECT data_json FROM singletons WHERE name='quotas'").fetchone()[0])
    assert "enabled" not in stored
    assert stored["policy"]["ping"] == dict.fromkeys(PROVIDER_TITLES, False)
    assert [entry["summary"] for entry in stored["settings_history"]] == ["Automatic Refresher turned off"]
    assert pings(store.get_quota_state().policy) == dict.fromkeys(PROVIDER_TITLES, False)


def test_a_state_with_no_record_uses_the_default_policy(store):
    state = store.get_quota_state()
    assert state.policy == QuotaPolicy()
    assert state.last_scheduled_at is None


def test_the_first_scheduled_claim_is_due_and_records_when_it_was_claimed(store):
    run = store.claim_quota_run("cron", only_if_due=True)
    assert run.source == "cron"
    assert store.get_quota_state().last_scheduled_at == NOW


def test_an_early_scheduled_claim_raises_without_creating_a_run_or_history(store):
    store.finish_quota_run(store.claim_quota_run("cron", only_if_due=True))
    with pytest.raises(QuotaNotDue) as early:
        store.claim_quota_run("cron", only_if_due=True)
    assert early.value.next_due_at == NOW + timedelta(minutes=30)
    state = store.get_quota_state()
    assert state.active_run is None
    assert len(state.history) == 1


def test_claims_that_are_not_conditional_or_not_scheduled_ignore_the_interval(store):
    store.finish_quota_run(store.claim_quota_run("cron", only_if_due=True))
    for source in ("manual", "check"):
        store.finish_quota_run(store.claim_quota_run(source, only_if_due=True))
        assert store.get_quota_state().last_scheduled_at == NOW
    store.finish_quota_run(store.claim_quota_run("cron"))  # An unconditional cron claim is still a scheduled run.
    assert len(store.get_quota_state().history) == 4


def test_a_scheduled_claim_is_due_again_after_the_interval_less_the_tolerance(store, monkeypatch):
    store.finish_quota_run(store.claim_quota_run("cron", only_if_due=True))
    set_clock(monkeypatch, NOW + timedelta(minutes=28, seconds=29))
    with pytest.raises(QuotaNotDue):
        store.claim_quota_run("cron", only_if_due=True)
    set_clock(monkeypatch, NOW + timedelta(minutes=28, seconds=30))
    assert store.claim_quota_run("cron", only_if_due=True) is not None
    assert store.get_quota_state().last_scheduled_at == NOW + timedelta(minutes=28, seconds=30)


@pytest.fixture
def api(store, monkeypatch):
    monkeypatch.setenv("WEB_UI_USERNAME", "admin")
    monkeypatch.setenv("WEB_UI_PASSWORD", "password")
    dispatch = MagicMock()
    monkeypatch.setattr(_routes, "_dispatch", dispatch)
    set_default_store(store)
    try:
        with TestClient(create_app()) as client:
            client.auth = ("admin", "password")
            client.dispatch = dispatch
            yield client
    finally:
        set_default_store(None)


def test_the_page_exposes_the_policy_and_schedule_but_not_the_retired_switch(api):
    page = api.get("/api/quotas").json()
    assert page["policy"] == QuotaPolicy().model_dump()
    assert (page["last_scheduled_at"], page["next_scheduled_at"]) == (None, None)
    assert "enabled" not in page


def test_the_routes_require_authentication(api):
    api.auth = None
    assert api.put("/api/quotas/policy", json=QuotaPolicy().model_dump()).status_code == 401


def test_a_valid_policy_is_saved_summarised_and_returned_as_the_page(api):
    body = QuotaPolicy(ping=PingSettings(codex=False), interval_minutes=60).model_dump()
    response = api.put("/api/quotas/policy", json=body)
    assert response.status_code == 200
    page = response.json()
    assert page["policy"] == body
    assert [change["summary"] for change in page["settings_history"]] == ["Codex pings off; interval 60 min"]
    assert api.get("/api/quotas").json()["policy"] == body
    assert api.put("/api/quotas/policy", json=body).json()["settings_history"] == page["settings_history"]


@pytest.mark.parametrize("change,mentions", [
    ({"interval_minutes": 4}, "interval_minutes: Must be a multiple of 5"),
    ({"interval_minutes": 7}, "interval_minutes: Must be a multiple of 5"),
    ({"interval_minutes": 361}, "interval_minutes"),
    ({"interval_minutes": "30"}, "interval_minutes"),
    ({"ping": {"antigravity": True, "codex": "yes", "claude": True, "opencode": True}}, "ping.codex"),
    ({"no_ping": {"enabled": True, "start": "24:00", "end": "06:00", "timezone": "UTC"}}, "no_ping.start"),
    ({"no_ping": {"enabled": True, "start": "00:00", "end": "6:00", "timezone": "UTC"}}, "no_ping.end"),
    ({"no_ping": {"enabled": True, "start": "00:00", "end": "06:00", "timezone": "Mars/Olympus"}}, "Mars/Olympus"),
    ({"no_ping": {"enabled": True, "start": "06:00", "end": "06:00", "timezone": "UTC"}}, "must differ"),
])
def test_an_invalid_policy_is_rejected_with_a_readable_detail_and_changes_nothing(api, change, mentions):
    response = api.put("/api/quotas/policy", json={**QuotaPolicy().model_dump(), **change})
    assert response.status_code == 422
    assert isinstance(response.json()["detail"], str) and mentions in response.json()["detail"]
    page = api.get("/api/quotas").json()
    assert page["policy"] == QuotaPolicy().model_dump()
    assert page["settings_history"] == []


def test_a_first_cron_tick_creates_a_run_and_schedules_the_next_one(api):
    response = api.post("/api/quotas/refresh", json={"source": "cron"})
    assert response.status_code == 202
    assert response.json()["source"] == "cron"
    page = api.get("/api/quotas").json()
    assert page["last_scheduled_at"].startswith("2026-11-27T15:00:00")
    assert page["next_scheduled_at"].startswith("2026-11-27T15:30:00")


def test_an_early_cron_tick_answers_not_due_and_creates_no_run_or_history(api, store, monkeypatch):
    first = api.post("/api/quotas/refresh", json={"source": "cron"}).json()
    store.finish_quota_run(store.get_quota_state().active_run)
    before = api.get("/api/quotas").json()
    set_clock(monkeypatch, NOW + timedelta(minutes=5))
    response = api.post("/api/quotas/refresh", json={"source": "cron"})
    assert response.status_code == 200
    assert response.json() == {"skipped": "not_due", "next_due_at": before["next_scheduled_at"]}
    after = api.get("/api/quotas").json()
    assert after["history_total"] == before["history_total"] == 1
    assert after["history"][0]["id"] == first["id"]
    assert after["active_run"] is None
    assert after["last_scheduled_at"] == before["last_scheduled_at"]
    api.dispatch.assert_called_once()


def test_a_not_due_tick_is_not_a_conflict_while_a_run_is_still_active(api, monkeypatch):
    first = api.post("/api/quotas/refresh", json={"source": "cron"}).json()
    set_clock(monkeypatch, NOW + timedelta(minutes=5))
    assert api.post("/api/quotas/refresh", json={"source": "cron"}).status_code == 200
    assert api.get("/api/quotas").json()["active_run"]["id"] == first["id"]


def test_a_due_tick_after_the_interval_creates_a_run(api, store, monkeypatch):
    api.post("/api/quotas/refresh", json={"source": "cron"})
    store.finish_quota_run(store.get_quota_state().active_run)
    set_clock(monkeypatch, NOW + timedelta(minutes=29, seconds=58))
    response = api.post("/api/quotas/refresh", json={"source": "cron"})
    assert response.status_code == 202
    assert api.get("/api/quotas").json()["last_scheduled_at"].startswith("2026-11-27T15:29:58")
    assert api.dispatch.call_count == 2


def test_a_due_tick_during_an_active_run_is_a_conflict_and_does_not_move_the_schedule(api, monkeypatch):
    assert api.put("/api/quotas/policy", json={**QuotaPolicy().model_dump(), "interval_minutes": 5}).status_code == 200
    api.post("/api/quotas/refresh", json={"source": "cron"})
    set_clock(monkeypatch, NOW + timedelta(minutes=4))
    assert api.post("/api/quotas/refresh", json={"source": "cron"}).status_code == 409
    assert api.get("/api/quotas").json()["last_scheduled_at"].startswith("2026-11-27T15:00:00")


def test_manual_and_check_runs_ignore_the_interval_and_do_not_move_the_schedule(api, store, monkeypatch):
    api.post("/api/quotas/refresh", json={"source": "cron"})
    store.finish_quota_run(store.get_quota_state().active_run)
    for source in ("manual", "check"):
        set_clock(monkeypatch, NOW + timedelta(minutes=1))
        assert api.post("/api/quotas/refresh", json={"source": source}).status_code == 202
        store.finish_quota_run(store.get_quota_state().active_run)
    assert api.get("/api/quotas").json()["last_scheduled_at"].startswith("2026-11-27T15:00:00")


def test_changing_the_interval_moves_the_next_run_and_the_due_rule(api, store, monkeypatch):
    api.post("/api/quotas/refresh", json={"source": "cron"})
    store.finish_quota_run(store.get_quota_state().active_run)
    page = api.put("/api/quotas/policy", json={**QuotaPolicy().model_dump(), "interval_minutes": 360}).json()
    assert page["next_scheduled_at"].startswith("2026-11-27T21:00:00")
    set_clock(monkeypatch, NOW + timedelta(hours=1))
    assert api.post("/api/quotas/refresh", json={"source": "cron"}).status_code == 200
    api.put("/api/quotas/policy", json={**QuotaPolicy().model_dump(), "interval_minutes": 5})
    assert api.post("/api/quotas/refresh", json={"source": "cron"}).status_code == 202


def test_a_missing_dispatcher_is_reported_before_anything_is_claimed(api, monkeypatch):
    monkeypatch.setattr(_routes, "_dispatch", None)
    assert api.post("/api/quotas/refresh", json={"source": "cron"}).status_code == 503
    assert api.get("/api/quotas").json()["last_scheduled_at"] is None


def test_the_openapi_schema_documents_both_refresh_outcomes_and_the_policy_route(api):
    paths = api.get("/openapi.json").json()["paths"]
    assert {"get", "put"} <= set(paths["/api/quotas"]) | set(paths["/api/quotas/policy"])
    assert "post" not in paths.get("/api/quotas/settings", {})
    assert {"200", "202"} <= set(paths["/api/quotas/refresh"]["post"]["responses"])
