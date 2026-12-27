"""Factory Docs Vercel publisher and production deploy-info verification."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from sandbox.vercel._credentials import VercelCredentials, host_vercel_store
from sandbox.vercel._docs import publish_docs_to_vercel, verify_docs_deployment
from sandbox.vercel._errors import VercelError
from sandbox.vercel._source import SourceDeployment
from sandbox.vercel._store import VercelStore

COMMIT = "a" * 40
OTHER = "b" * 40
PROJECT = "prj-docs"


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


def test_publish_submits_once_with_the_shared_connection(tmp_path):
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


def test_publish_requires_the_docs_project_id(tmp_path):
    site = tmp_path / "site"
    site.mkdir()
    with pytest.raises(VercelError, match="FACTORY_DOCS_VERCEL_PROJECT_ID"):
        publish_docs_to_vercel(
            site, project_id=" ", commit=COMMIT, target_url="https://docs.apps.example.com",
            credentials=FakeCredentials(), deploy_fn=lambda *_a: pytest.fail("deploy must not run"),
        )


def test_publish_requires_a_connected_vercel_account(tmp_path):
    site = tmp_path / "site"
    site.mkdir()
    class Disconnected(FakeCredentials):
        def connection(self):
            return None

    with pytest.raises(VercelError, match="not connected") as error:
        publish_docs_to_vercel(
            site, project_id=PROJECT, commit=COMMIT, target_url="https://docs.apps.example.com",
            credentials=Disconnected(),
            deploy_fn=lambda *_a: pytest.fail("deploy must not run"),
        )
    assert error.value.status == 401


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


def test_publisher_refreshes_an_expired_shared_connection(tmp_path):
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
    credentials = VercelCredentials(store, transport=Transport(), clock=lambda: 2000.0)
    site = tmp_path / "site"
    site.mkdir()
    seen = {}

    def deploy(_site, _project, _commit):
        seen["token"] = credentials.access_token()
        return SourceDeployment(id="dpl_3", url="dpl-3.vercel.app", state="READY")

    publish_docs_to_vercel(
        site, project_id=PROJECT, commit=COMMIT, target_url="https://docs.apps.example.com",
        credentials=credentials, deploy_fn=deploy,
    )
    assert seen["token"] == "access-new"
    assert store.connection()["access_token"] == "access-new"
    assert store.connection()["refresh_token"] == "refresh-new"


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
