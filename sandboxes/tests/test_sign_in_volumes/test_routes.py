"""The CLI transport's routes: slots, lease tokens and names go out; blobs never do. Authenticated like admin routes."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sandbox._auth import check_authentication
from sandbox.sign_in_volumes import _routes
from sandbox.sign_in_volumes._transport import FactoryBackendTransport
from sandbox.sign_in_volumes._modal import RUNNING
from sign_in_volumes_support import slot_files

pytestmark = pytest.mark.slow_sandbox

SECRETS = ("synthetic-access", "synthetic-refresh")


@pytest.fixture
def client(h, monkeypatch):
    monkeypatch.setenv("CODEX_PROFILE_VOLUME_PREFIX", "factory-codex")
    monkeypatch.setenv("CLAUDE_PROFILE_VOLUME_PREFIX", "factory-claude")
    monkeypatch.setattr(_routes, "_service", lambda: h.service)
    app = FastAPI()
    app.include_router(_routes.create_router())
    app.dependency_overrides[check_authentication] = lambda: None
    return TestClient(app)


def test_the_routes_require_the_admin_authentication():
    router = _routes.create_router()
    assert all(
        any(dependency.call is check_authentication for dependency in route.dependant.dependencies)
        for route in router.routes
    )


def test_a_cli_launch_gets_a_slot_a_token_and_the_volume_identity_never_a_blob(h, client):
    h.sign_in("codex", "a@example.test")
    h.sign_in("claude", "b@example.test")
    response = client.post("/api/sign-ins/sandbox/launch", json={"sandbox_name": "sb-1", "app_name": "repo"})
    assert response.status_code == 200
    body = response.json()
    codex = next(item for item in body["providers"] if item["provider"] == "codex")
    assert codex["slot"] == "A" and codex["volume"] == "factory-codex-a"
    assert codex["volume_id"] == "vo-factory-codex-a" and codex["environment"] == "main"
    assert codex["lease_token"] and codex["reason"] is None
    assert not any(secret in response.text for secret in SECRETS)


def test_bind_and_release_by_token(h, client):
    h.sign_in("codex", "a@example.test")
    token = client.post("/api/sign-ins/sandbox/launch", json={"sandbox_name": "sb-1", "app_name": "repo"}).json()[
        "providers"][0]["lease_token"]
    h.modal.verdicts["sb-1"] = RUNNING
    bound = client.post(f"/api/sign-ins/sandbox/{token}/bind", json={"sandbox_name": "sb-1", "sandbox_id": "sb-obj-1"})
    assert bound.json() == {"bound": True}
    status = client.get("/api/sign-ins/sandbox/status").json()["copies"]
    assert [(row["sandbox"], row["bound"]) for row in status] == [("sb-1", True)]
    assert client.post("/api/sign-ins/sandbox/unknown-token/release", json={}).json() == {"result": "unknown", "sandbox": None}
    assert client.post("/api/sign-ins/sandbox/unknown-token/bind", json={"sandbox_name": "x", "sandbox_id": "y"}).json() == {"bound": False}


def test_an_unknown_provider_selection_is_refused(client):
    response = client.post("/api/sign-ins/sandbox/launch", json={
        "sandbox_name": "sb-1", "app_name": "repo", "sign_ins": {"gemini": "automatic"}})
    assert response.status_code == 400


def test_a_selected_account_that_cannot_be_leased_is_a_409_with_its_reason(h, client):
    accounts = [h.account_of(h.sign_in("codex", f"{name.lower()}@example.test", name=name))
                for name in ("Work", "Personal", "Third")]
    response = client.post("/api/sign-ins/sandbox/launch", json={
        "sandbox_name": "sb-1", "app_name": "repo", "sign_ins": {"codex": accounts}})
    assert response.status_code == 409
    assert response.json() == {"detail": {
        "code": "sign_in_unavailable", "message": "The selected Codex account Third is unavailable (all_slots_in_use).",
        "provider": "codex", "account_id": accounts[2], "account_name": "Third", "reason": "all_slots_in_use"}}
    assert not any(secret in response.text for secret in SECRETS)
    assert h.lease_rows() == 0


def test_the_import_route_reports_names_and_counts(h, client, monkeypatch):
    monkeypatch.setattr("sandbox.sign_in_volumes._import.slot_prefixes", lambda: {"codex": "factory-codex", "claude": ""})
    h.modal.put("factory-codex-a", slot_files("codex", "a@example.test"))
    response = client.post("/api/sign-in-accounts/import-modal-volumes")
    assert response.status_code == 200
    assert response.json()["counts"]["imported"] == 1
    assert not any(secret in response.text for secret in SECRETS)


def test_the_cli_refuses_an_insecure_or_unauthenticated_endpoint():
    with pytest.raises(RuntimeError):
        FactoryBackendTransport({"MODAL_SANDBOX_ENDPOINT_URL": "https://factory.example.test", "WEB_UI_USERNAME": "u"})
    with pytest.raises(RuntimeError):
        FactoryBackendTransport({"MODAL_SANDBOX_ENDPOINT_URL": "http://factory.example.test",
                                 "WEB_UI_USERNAME": "u", "WEB_UI_PASSWORD": "p"})
    assert FactoryBackendTransport({"MODAL_SANDBOX_ENDPOINT_URL": "https://factory.example.test/",
                                    "WEB_UI_USERNAME": "u", "WEB_UI_PASSWORD": "p"}).endpoint == "https://factory.example.test"
