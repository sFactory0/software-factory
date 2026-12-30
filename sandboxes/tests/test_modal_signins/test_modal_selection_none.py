"""Explicit ``none`` on the Modal CLI claim and transport paths (ADR 0214)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sandbox._auth import check_authentication
from sandbox.modal_signins import ModalSignInsService, _routes
from sandbox.modal_signins._launch import modal_sign_ins_for_launch
from modal_signins_support import FakeSandbox, Harness

pytestmark = pytest.mark.slow_sandbox

CONFIG = {"MODAL_SANDBOX_ENDPOINT_URL": "https://factory.example.test", "WEB_UI_USERNAME": "u", "WEB_UI_PASSWORD": "p"}


def _client(service, monkeypatch):
    monkeypatch.setattr(_routes, "_service", lambda: service)
    app = FastAPI()
    app.include_router(_routes.create_router())
    app.dependency_overrides[check_authentication] = lambda: None
    return TestClient(app)


def test_explicit_none_on_a_cli_claim_leases_nothing_and_reports_not_selected(tmp_path, monkeypatch):
    h = Harness(tmp_path)
    h.sign_in("codex", "a@example.test", "Work")
    h.sign_in("antigravity", "subject-1", "Google")
    sandbox = FakeSandbox()
    service = ModalSignInsService(
        signs=h.signs, store=h.store,
        client_factory=lambda profile: f"client-{profile}",
        sandbox_factory=lambda sandbox_id, *, client: sandbox,
    )
    client = _client(service, monkeypatch)
    response = client.post("/api/sign-ins/sandbox/launch", json={
        "sandbox_name": "sb-1", "app_name": "repo",
        "sign_ins": {"codex": "none", "antigravity": "none"},
    })

    assert response.status_code == 200
    entries = {entry["provider"]: entry for entry in response.json()["providers"]}
    assert (entries["codex"]["sign_in_id"], entries["codex"]["reason"]) == (None, "not_selected")
    assert entries["codex"]["lease_token"] is None
    assert (entries["antigravity"]["sign_in_id"], entries["antigravity"]["reason"]) == (None, "not_selected")
    assert entries["claude"]["reason"] == "none_configured"
    assert h.lease_rows() == 0
    assert h.signs.eligibility("codex")[0]["eligible"] is True


def test_cli_remote_none_selection_logs_not_selected_and_leases_nothing(tmp_path, monkeypatch):
    h = Harness(tmp_path)
    h.sign_in("codex", "a@example.test", "Work")
    h.sign_in("antigravity", "subject-1", "Google")
    service = ModalSignInsService(
        signs=h.signs, store=h.store,
        client_factory=lambda profile: f"client-{profile}",
        sandbox_factory=lambda sandbox_id, *, client: FakeSandbox(),
    )

    class Backend:
        def __init__(self, config):
            self.endpoint = "https://factory.example.test"

        def launch(self, body):
            return service.claim_for_cli(body)

        def bind(self, token, body):
            return {"bound": service.bind(token, body)}

        def release(self, token, body):
            return service.release(token, body)

    monkeypatch.setattr("sandbox.modal_signins._launch.FactoryBackendTransport", Backend)
    monkeypatch.setattr("sandbox.modal_signins._launch.is_in_process", lambda: False)
    request = SimpleNamespace(profile=None, sign_ins={"codex": "none", "antigravity": "none"})
    env: dict[str, str] = {}
    logs: list[str] = []
    with modal_sign_ins_for_launch(CONFIG, request, None, logs.append, sandbox_name="sb-1", app_name="repo",
                                   in_process=False) as claims:
        claims.apply_env(env)
        assert "CODEX_HOME" not in env
        claims.attach(FakeSandbox())
    assert logs == [
        "Codex Sign-in: none (not_selected)",
        "Claude Sign-in: none (none_configured)",
        "Antigravity Sign-in: none (not_selected)",
        "OpenCode Sign-in: none (factory_host_only)",
    ]
    rows = {row["provider"]: row for row in claims.report()}
    assert (rows["codex"]["sign_in_id"], rows["codex"]["reason"]) == (None, "not_selected")
    assert (rows["antigravity"]["sign_in_id"], rows["antigravity"]["reason"]) == (None, "not_selected")
    assert h.lease_rows() == 0
