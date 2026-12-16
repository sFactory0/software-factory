"""Routes and app coordination that record Sandbox Termination Evidence."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import base64
import os
from unittest.mock import patch

from fastapi.testclient import TestClient

from sandbox.apps import (
    FactoryAppRecord,
    FactoryStateStore,
    LaunchCoordinator,
    set_default_store,
    set_launch_dispatcher,
)
from sandbox.apps._features import SandboxFeatures
from sandbox.terminations import get_termination
from sandbox.web import app


def _auth() -> dict[str, str]:
    return {"Authorization": f"Basic {base64.b64encode(b'operator:password').decode()}"}


def _features(sandbox_id: str = "sb-1", **overrides) -> SandboxFeatures:
    base = dict(
        sandbox_id=sandbox_id,
        sandbox_name="demo-1234",
        app_name="demo",
        profile="alpha",
        backend="modal",
        t3=True,
        timeout_secs=86400,
        software_factory_commit="b" * 40,
        created_at="2026-12-15T00:00:00+00:00",
    )
    base.update(overrides)
    return SandboxFeatures(**base)


class _Handle:
    def __init__(self, *, poll_code, tags):
        self._poll_code = poll_code
        self._tags = tags

    def poll(self):
        return self._poll_code

    def get_tags(self):
        return self._tags


def _iso(dt: datetime) -> str:
    return dt.replace(microsecond=0).isoformat()


def test_terminate_records_operator_evidence_and_cleans_up(tmp_path):
    store = FactoryStateStore(root_dir=tmp_path)
    set_default_store(store)
    try:
        store.record_sandbox_features(_features())
        store.save_app(FactoryAppRecord(
            app_id="app-1", slug="demo", title="Demo", status="ready", sandbox_id="sb-1",
        ))
        client = TestClient(app, headers=_auth())
        with patch.dict(os.environ, {"WEB_UI_USERNAME": "operator", "WEB_UI_PASSWORD": "password"}), \
                patch("sandbox.web.terminate_sandbox", return_value={
                    "id": "sb-1", "status": "terminated", "exit_code": 137, "profile": "alpha",
                }):
            response = client.post("/api/sandboxes/sb-1/terminate?profile=alpha")

        assert response.status_code == 200
        evidence = get_termination(store, "sb-1")
        assert evidence is not None
        assert (evidence.reason, evidence.source, evidence.exit_code) == ("operator_terminated", "factory", 137)
        assert evidence.stopped_at and evidence.observed_at
        assert (evidence.sandbox_name, evidence.profile, evidence.app_name) == ("demo-1234", "alpha", "demo")
        assert store.get_sandbox_features("sb-1") is None
        assert store.get_app("app-1") is None
    finally:
        set_default_store(None)


def test_list_sandboxes_discovers_terminated_modal_sandbox_and_shows_unknown_with_evidence(tmp_path):
    store = FactoryStateStore(root_dir=tmp_path)
    set_default_store(store)
    try:
        store.record_sandbox_features(_features())
        handle = _Handle(
            poll_code=137,
            tags={"created_at": "2026-12-15T00:00:00+00:00", "timeout_secs": "86400"},
        )
        client = TestClient(app, headers=_auth())
        with patch.dict(os.environ, {"WEB_UI_USERNAME": "operator", "WEB_UI_PASSWORD": "password"}), \
                patch("sandbox.web.get_sandboxes", return_value=[]), \
                patch("modal.Sandbox.from_id", return_value=handle), \
                patch("sandbox.profiles.get_client_for_profile", return_value=None):
            response = client.get("/api/sandboxes?all_apps=true&profile=alpha")

        assert response.status_code == 200
        rows = {row["id"]: row for row in response.json()}
        assert set(rows) == {"sb-1"}
        row = rows["sb-1"]
        assert row["running"] is False
        assert row["exit_code"] == 137
        assert row["termination"]["reason"] == "unknown"
        assert row["termination"]["source"] == "observed"
        assert row["termination"]["stopped_at"] is None
        assert row["termination"]["observed_at"]
        assert row["termination"]["exit_code"] == 137
        assert row["termination"]["timeout_secs"] == 86400
        assert get_termination(store, "sb-1") is not None
    finally:
        set_default_store(None)


def test_list_sandboxes_marks_confirmed_lifetime_expiry(tmp_path):
    store = FactoryStateStore(root_dir=tmp_path)
    set_default_store(store)
    try:
        now = datetime.now(timezone.utc)
        created = _iso(now - timedelta(hours=24, minutes=1))
        store.record_sandbox_features(_features(created_at=created))
        handle = _Handle(
            poll_code=124,
            tags={"created_at": created, "timeout_secs": "86400"},
        )
        client = TestClient(app, headers=_auth())
        with patch.dict(os.environ, {"WEB_UI_USERNAME": "operator", "WEB_UI_PASSWORD": "password"}), \
                patch("sandbox.web.get_sandboxes", return_value=[]), \
                patch("modal.Sandbox.from_id", return_value=handle), \
                patch("sandbox.profiles.get_client_for_profile", return_value=None):
            response = client.get("/api/sandboxes?all_apps=true&profile=alpha")

        assert response.status_code == 200
        row = next(item for item in response.json() if item["id"] == "sb-1")
        assert row["termination"]["reason"] == "lifetime_reached"
        assert row["termination"]["source"] == "observed"
        assert row["exit_code"] == 124
    finally:
        set_default_store(None)


def test_list_sandboxes_shows_expired_docker_record_as_stopped_lifetime(tmp_path):
    store = FactoryStateStore(root_dir=tmp_path)
    set_default_store(store)
    try:
        now = datetime.now(timezone.utc)
        expires = _iso(now - timedelta(minutes=1))
        store.record_sandbox_features(_features(
            "docker-1", backend="docker", expires_at=expires, timeout_secs=None,
        ))
        client = TestClient(app, headers=_auth())
        with patch.dict(os.environ, {"WEB_UI_USERNAME": "operator", "WEB_UI_PASSWORD": "password"}), \
                patch("sandbox.web.get_sandboxes", return_value=[]):
            response = client.get("/api/sandboxes?all_apps=true&profile=alpha")

        assert response.status_code == 200
        rows = response.json()
        assert len(rows) == 1
        row = rows[0]
        assert (row["id"], row["running"], row["backend"]) == ("docker-1", False, "docker")
        assert row["termination"]["reason"] == "lifetime_reached"
        assert row["termination"]["stopped_at"] == expires
    finally:
        set_default_store(None)


def test_listing_factory_apps_records_termination_before_pruning(tmp_path):
    store = FactoryStateStore(root_dir=tmp_path)
    store.record_sandbox_features(_features("sb-exited"))
    store.save_app(FactoryAppRecord(
        app_id="app-exited", slug="exited", title="Exited", status="ready", sandbox_id="sb-exited",
    ))
    handle = _Handle(
        poll_code=137,
        tags={"created_at": "2026-12-15T00:00:00+00:00", "timeout_secs": "86400"},
    )
    coordinator = LaunchCoordinator(
        store=store,
        sandbox_from_id_fn=lambda *_args, **_kwargs: handle,
        list_snapshots_fn=lambda **_kwargs: [],
        env={},
    )

    views = coordinator.list_apps_with_status()

    assert views == []
    assert store.get_app("app-exited") is None
    evidence = get_termination(store, "sb-exited")
    assert evidence is not None
    assert (evidence.reason, evidence.source, evidence.exit_code) == ("unknown", "observed", 137)
