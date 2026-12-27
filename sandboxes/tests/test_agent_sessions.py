"""Agent Workflows issue short-lived, revocable browser sessions without the Basic Auth password (ADR 0232)."""

from __future__ import annotations

import json

from fastapi.testclient import TestClient
import pytest

from sandbox.agent_sessions import _cli as agent_session_cli
from sandbox.agent_sessions import _routes as agent_session_routes
from sandbox.agent_sessions import _store as agent_session_store
from sandbox.agent_sessions._store import (
    BOOTSTRAP_SECONDS,
    DEFAULT_SESSION_SECONDS,
    DEFAULT_WORKFLOW_SECONDS,
    MAX_WORKFLOW_SECONDS,
    AgentSessionError,
    AgentSessionStore,
)
from sandbox.factory_db import FactoryDatabase
from sandbox.web import create_app


class Clock:
    def __init__(self, now: float = 1_000.0):
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> float:
        self.now += seconds
        return self.now


@pytest.fixture
def store(tmp_path):
    clock = Clock()
    return AgentSessionStore(FactoryDatabase(tmp_path / "factory.db"), clock=clock), clock


def test_start_exchange_and_refresh_are_bounded_and_store_only_digests(store):
    sessions, clock = store
    started = sessions.start(
        label="Core Factory Stack acceptance",
        ttl_seconds=10 * 24 * 60 * 60,
        session_ttl_seconds=10 * 24 * 60 * 60,
    )

    assert started.workflow_deadline == clock.now + MAX_WORKFLOW_SECONDS
    assert started.bootstrap_expires_at == clock.now + BOOTSTRAP_SECONDS
    assert started.session_ttl_seconds == DEFAULT_SESSION_SECONDS
    bootstraps = _rows(sessions, "SELECT digest FROM agent_session_bootstraps")
    assert started.code not in " ".join(bootstraps)

    exchanged = sessions.exchange(started.code)
    assert exchanged.workflow_id == started.workflow_id
    assert exchanged.expires_at == clock.now + DEFAULT_SESSION_SECONDS
    assert sessions.verify(exchanged.token).workflow_id == started.workflow_id
    with pytest.raises(AgentSessionError):
        sessions.exchange(started.code)

    stored = _rows(sessions, "SELECT digest FROM agent_session_bootstraps")
    stored += _rows(sessions, "SELECT digest FROM agent_sessions")
    assert started.code not in " ".join(stored)
    assert exchanged.token not in " ".join(stored)

    clock.advance(1_200)
    refreshed = sessions.refresh(exchanged.token)
    assert refreshed.expires_at == clock.now + DEFAULT_SESSION_SECONDS


def _rows(sessions: AgentSessionStore, sql: str) -> list[str]:
    with sessions.database.read() as connection:
        return [str(row[0]) for row in connection.execute(sql).fetchall()]


def test_refresh_never_extends_past_the_workflow_deadline(store):
    sessions, clock = store
    started = sessions.start(ttl_seconds=2_400)
    exchanged = sessions.exchange(started.code)
    clock.advance(1_500)
    refreshed = sessions.refresh(exchanged.token)

    assert refreshed.expires_at == started.workflow_deadline
    clock.advance(900)
    assert sessions.verify(exchanged.token) is None
    with pytest.raises(AgentSessionError):
        sessions.refresh(exchanged.token)


def test_login_code_expires_and_end_revokes_the_workflow_idempotently(store):
    sessions, clock = store
    expired = sessions.start()
    clock.advance(BOOTSTRAP_SECONDS + 1)
    with pytest.raises(AgentSessionError):
        sessions.exchange(expired.code)

    active = sessions.start()
    exchanged = sessions.exchange(active.code)
    ended = sessions.end(active.workflow_id)
    assert ended.found is True and ended.revoked_sessions == 1
    assert sessions.verify(exchanged.token) is None
    with pytest.raises(AgentSessionError):
        sessions.refresh(exchanged.token)
    again = sessions.end(active.workflow_id)
    assert again.found is True and again.revoked_sessions == 0
    assert sessions.end("missing").found is False


def test_default_workflow_lasts_eight_hours(store):
    sessions, clock = store
    started = sessions.start()
    assert started.workflow_deadline == clock.now + DEFAULT_WORKFLOW_SECONDS


@pytest.fixture
def client(tmp_path, monkeypatch):
    clock = Clock()
    sessions = AgentSessionStore(FactoryDatabase(tmp_path / "factory.db"), clock=clock)
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "private-password")
    monkeypatch.setattr(agent_session_store, "default_agent_session_store", lambda: sessions)
    monkeypatch.setattr(agent_session_routes, "default_agent_session_store", lambda: sessions)
    with TestClient(create_app()) as operator:
        operator.auth = ("operator", "private-password")
        yield operator, sessions, clock


def test_agent_session_reaches_normal_routes_but_not_password_reauth(client):
    from sandbox.credentials_transfer import LOGIN_GATE

    operator, sessions, _ = client
    started = sessions.start()
    exchanged = operator.post("/api/agent-session/exchange", json={"code": started.code})
    assert exchanged.status_code == 200
    assert exchanged.headers["cache-control"] == "no-store"
    token = exchanged.json()["token"]
    assert started.code not in exchanged.text
    assert operator.post("/api/agent-session/exchange", json={"code": started.code}).status_code == 401

    operator.auth = None
    headers = {"X-Agent-Session": token}
    validated = operator.get("/api/agent-session/validate", headers=headers)
    assert validated.status_code == 200 and validated.json()["valid"] is True
    assert operator.get("/api/version", headers=headers).status_code == 200
    refreshed = operator.post("/api/agent-session/refresh", headers=headers)
    assert refreshed.status_code == 200 and refreshed.headers["cache-control"] == "no-store"

    reauth = operator.post(
        "/api/credentials-transfer/export",
        headers=headers,
        json={"login_password": "wrong", "passphrase": "a long enough passphrase"},
    )
    assert reauth.status_code == 403
    LOGIN_GATE.reset()
    assert operator.get("/api/version", headers={"X-Agent-Session": "not-a-session"}).status_code == 401

    sessions.end(started.workflow_id)
    assert operator.get("/api/agent-session/validate", headers=headers).status_code == 401
    assert operator.get("/api/version", headers=headers).status_code == 401


def test_basic_auth_still_works_alongside_agent_sessions(client):
    operator, sessions, _ = client
    assert operator.get("/api/version").status_code == 200
    operator.auth = None
    assert operator.get("/api/version").status_code == 401
    started = sessions.start()
    assert operator.post(
        "/api/agent-session/exchange",
        auth=("operator", "private-password"),
        json={"code": started.code},
    ).status_code == 200


def test_cli_starts_and_ends_a_local_workflow_without_the_password(monkeypatch, tmp_path, capsys):
    clock = Clock()
    sessions = AgentSessionStore(FactoryDatabase(tmp_path / "factory.db"), clock=clock)
    monkeypatch.setenv("FACTORY_BACKEND_LOCAL", "1")
    monkeypatch.setenv("APPS_BASE_DOMAIN", "factory.example.com")
    monkeypatch.delenv("FACTORY_PUBLIC_URL", raising=False)
    monkeypatch.delenv("WEB_UI_PASSWORD", raising=False)
    monkeypatch.setattr(agent_session_store, "default_agent_session_store", lambda: sessions)

    assert agent_session_cli.main(["start", "--ttl-seconds", "7200"]) == 0
    started = json.loads(capsys.readouterr().out)
    assert started["login_url"].startswith("https://factory.example.com/api/agent-session/login?code=")
    assert started["workflow_deadline"].endswith("Z")
    code = started["login_url"].split("code=", 1)[1]
    exchanged = sessions.exchange(code)

    assert agent_session_cli.main(["end", started["workflow_id"]]) == 0
    ended = json.loads(capsys.readouterr().out)
    assert ended == {"found": True, "revoked_sessions": 1, "workflow_id": started["workflow_id"]}
    assert sessions.verify(exchanged.token) is None


def test_remote_cli_uses_the_installed_host_service_module(monkeypatch):
    from sandbox.agent_sessions import _cli

    for name in ("FACTORY_HOST_SERVICE_ROLE", "FACTORY_HOST_SERVICE_ROOT"):
        monkeypatch.delenv(name, raising=False)
    command = _cli._remote_command(["end", "workflow-1"])
    assert "docker compose" not in command and "docker exec" not in command
    assert "/opt/factory-backend/live/current/.venv/bin/python" in command
    assert "--env-file /opt/factory-backend/live/current/.env" in command
    assert "sandbox.host_service._runtime" in command
    assert "--module sandbox.agent_sessions._cli -- end workflow-1 --local" in command
    assert "FACTORY_STATE_DB_PATH" not in command

    monkeypatch.setenv("FACTORY_HOST_SERVICE_ROLE", "staging")
    staged = _cli._remote_command(["end", "workflow-1"])
    assert "/opt/factory-backend/staging/current/.venv/bin/python" in staged


def test_remote_cli_keeps_shell_sensitive_workflow_ids_quoted(monkeypatch):
    from sandbox.agent_sessions import _cli

    monkeypatch.delenv("FACTORY_HOST_SERVICE_ROLE", raising=False)
    command = _cli._remote_command(["end", "wf;$(rm -rf /)"])
    assert "end 'wf;$(rm -rf /)' --local" in command


def test_remote_cli_reads_host_service_role_and_root_from_root_dotenv(tmp_path, monkeypatch):
    from sandbox.agent_sessions import _cli

    for name in ("FACTORY_HOST_SERVICE_ROLE", "FACTORY_HOST_SERVICE_ROOT"):
        monkeypatch.delenv(name, raising=False)
    (tmp_path / ".env").write_text(
        "FACTORY_HOST_SERVICE_ROLE=staging\nFACTORY_HOST_SERVICE_ROOT=/srv/factory-host\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(_cli, "resolve_factory_root", lambda: tmp_path)
    command = _cli._remote_command(["end", "workflow-1"])
    assert "/srv/factory-host/staging/current/.venv/bin/python" in command
    assert "--env-file /srv/factory-host/staging/current/.env" in command
