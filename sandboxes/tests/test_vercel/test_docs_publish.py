"""Factory Docs Vercel publisher submits once; explicit Refresh checks readiness and deploy-info."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from sandbox.deployments._progress import WaitingCheckpoint
from sandbox.vercel._credentials import VercelCredentials, host_vercel_store
from sandbox.vercel._docs import publish_docs_to_vercel, refresh_docs_deployment, verify_docs_deployment
from sandbox.vercel._errors import VercelError
from sandbox.vercel._source import SourceDeployment
from sandbox.vercel._store import VercelStore

COMMIT = "a" * 40
OTHER = "b" * 40
PROJECT = "prj-docs"


class FakeApi:
    def __init__(self, states):
        self.states = list(states)
        self.calls = []

    def deployment(self, deployment_id):
        self.calls.append(deployment_id)
        return self.states.pop(0)


class FakeCredentials:
    def __init__(self, connection=None):
        self._connection = connection or {"team_id": "team_1", "access_token": "token-1"}
        self.token_calls = 0

    def connection(self):
        return self._connection

    def access_token(self):
        self.token_calls += 1
        return self._connection["access_token"]


def _response(status=200, payload=None):
    return httpx.Response(status, json=payload, request=httpx.Request("GET", "https://docs.example.com"))


def _checkpoint(**updates) -> WaitingCheckpoint:
    fields = {
        "wait_kind": "deployment", "kind": "docs", "stack": "docs", "commit": COMMIT,
        "plan": {"project_id": PROJECT, "target_url": "https://docs.apps.example.com"},
        "deployment_ids": {"docs": "dpl_1"}, "deployment_commits": {"docs": COMMIT},
        "deployment_states": {"docs": "BUILDING"}, "provider_state": "BUILDING",
        "started_at": "2026-12-20T00:00:00Z", "updated_at": "2026-12-20T00:00:00Z",
    }
    fields.update(updates)
    return WaitingCheckpoint(**fields)


def test_publish_submits_without_waiting_and_refresh_verifies_once(tmp_path):
    site = tmp_path / "site"
    site.mkdir()
    calls = []

    def deploy(site_dir, project_id, commit):
        calls.append(("deploy", site_dir, project_id, commit))
        return SourceDeployment(id="dpl_1", url="docs-abc.vercel.app", state="BUILDING")

    logs = []
    result = publish_docs_to_vercel(
        site, project_id=PROJECT, commit=COMMIT, target_url="https://docs.apps.example.com",
        log_cb=logs.append, credentials=FakeCredentials(), deploy_fn=deploy,
    )
    assert result == {"id": "dpl_1", "url": "https://docs-abc.vercel.app", "state": "BUILDING"}
    assert calls == [("deploy", site, PROJECT, COMMIT)]
    assert any("Created Vercel deployment dpl_1" in line for line in logs)

    api = FakeApi([{"readyState": "READY"}])
    outcome, checkpoint, error = refresh_docs_deployment(
        _checkpoint().touched(refresh_requested_at="2026-12-20T00:05:00Z"),
        credentials=FakeCredentials(),
        api_factory=lambda token, *, team_id=None: api,
        request=lambda *_a, **_kw: _response(payload={"commit": COMMIT}),
    )
    assert outcome == "ready"
    assert error is None
    assert checkpoint.refresh_requested_at is None
    assert checkpoint.last_refresh_at is not None
    assert checkpoint.deployment_states["docs"] == "READY"
    assert api.calls == ["dpl_1"]


def test_publish_stops_on_a_failed_deployment_without_verifying(tmp_path):
    site = tmp_path / "site"
    site.mkdir()
    api = FakeApi([{"readyState": "ERROR"}])
    outcome, checkpoint, error = refresh_docs_deployment(
        _checkpoint(),
        credentials=FakeCredentials(),
        api_factory=lambda token, *, team_id=None: api,
        request=lambda *_a, **_kw: pytest.fail("verification must not run"),
    )
    assert outcome == "failed"
    assert "failed" in (error or "")
    assert checkpoint.error


def test_refresh_while_building_stays_waiting_without_verification():
    api = FakeApi([{"readyState": "BUILDING"}])
    outcome, checkpoint, error = refresh_docs_deployment(
        _checkpoint(),
        credentials=FakeCredentials(),
        api_factory=lambda token, *, team_id=None: api,
        request=lambda *_a, **_kw: pytest.fail("verification must not run"),
    )
    assert outcome == "waiting"
    assert error is None
    assert checkpoint.provider_state == "BUILDING"
    assert api.calls == ["dpl_1"]


def test_publish_requires_the_docs_project_id(tmp_path):
    site = tmp_path / "site"
    site.mkdir()
    with pytest.raises(VercelError, match="FACTORY_DOCS_VERCEL_PROJECT_ID"):
        publish_docs_to_vercel(
            site, project_id=" ", commit=COMMIT, target_url="https://docs.apps.example.com",
            credentials=FakeCredentials(), deploy_fn=lambda *_a: pytest.fail("deploy must not run"),
        )


def test_verify_checks_the_public_commit_once():
    payload = verify_docs_deployment(
        "https://docs.apps.example.com/", COMMIT,
        request=lambda *_a, **_kw: _response(payload={"commit": COMMIT}),
    )
    assert payload["commit"] == COMMIT


def test_verify_reports_a_mismatched_commit():
    with pytest.raises(VercelError, match="did not report"):
        verify_docs_deployment(
            "https://docs.apps.example.com", COMMIT,
            request=lambda *_a, **_kw: _response(payload={"commit": OTHER}),
        )


def test_publish_refreshes_an_expired_shared_connection_and_uses_the_new_token(tmp_path):
    from sandbox.vercel._device import DISCOVERY_URL

    class Transport:
        calls = []

        def __call__(self, method, url, *, form=None, json=None, headers=None):
            self.calls.append((method, url, form, headers))
            clean = url.split("?")[0]
            if clean == DISCOVERY_URL:
                return 200, {
                    "issuer": "https://vercel.com",
                    "device_authorization_endpoint": "https://api.vercel.com/login/oauth/device-authorization",
                    "token_endpoint": "https://api.vercel.com/login/oauth/token",
                    "revocation_endpoint": "https://api.vercel.com/login/oauth/token/revoke",
                }
            if clean.endswith("/login/oauth/token"):
                return 200, {"access_token": "access-new", "refresh_token": "refresh-new", "expires_in": 3600}
            raise AssertionError(f"unexpected {method} {url}")

    store = VercelStore(str(tmp_path / "factory.db"))
    store.save_connection(
        account_id="user_1", account_name="Operator", account_email="op@example.test",
        teams=[], team=None, access_token="access-old", refresh_token="refresh-old", expires_at=1000.0,
    )
    transport = Transport()
    credentials = VercelCredentials(store, transport=transport, clock=lambda: 2000.0)
    site = tmp_path / "site"
    site.mkdir()
    publish_docs_to_vercel(
        site, project_id=PROJECT, commit=COMMIT, target_url="https://docs.apps.example.com",
        credentials=credentials,
        deploy_fn=lambda *_a: SourceDeployment(id="dpl_3", url="dpl-3.vercel.app", state="READY"),
    )
    seen_tokens = []
    api = FakeApi([{"readyState": "READY"}])

    def api_factory(token, *, team_id=None):
        seen_tokens.append((token, team_id))
        return api

    outcome, _, error = refresh_docs_deployment(
        _checkpoint(deployment_ids={"docs": "dpl_3"}),
        credentials=credentials,
        api_factory=api_factory,
        request=lambda *_a, **_kw: _response(payload={"commit": COMMIT}),
    )
    assert outcome == "ready" and error is None
    assert store.connection()["access_token"] == "access-new"
    assert store.connection()["refresh_token"] == "refresh-new"
    assert seen_tokens == [("access-new", None)]


def test_publisher_uses_the_shared_factory_db_connection_without_the_backend(tmp_path, monkeypatch):
    database = tmp_path / "factory.db"
    store = VercelStore(str(database))
    store.save_connection(
        account_id="user_1", account_name="Operator", account_email="op@example.test",
        teams=[], team=None, access_token="access-1", refresh_token="refresh-1", expires_at=9999999999.0,
    )
    monkeypatch.setenv("FACTORY_STATE_DB_PATH", str(database))
    shared = host_vercel_store()
    assert shared.connection()["access_token"] == "access-1"
    credentials = VercelCredentials(shared)
    assert credentials.access_token() == "access-1"
    store.clear_connection()
