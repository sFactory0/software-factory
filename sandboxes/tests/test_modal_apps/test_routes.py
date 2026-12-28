"""Modal Apps route statuses, fixed errors, no-store headers, auth, and read-only maintenance admission."""

from __future__ import annotations

import base64
import os
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from sandbox.apps import FactoryStateStore
from sandbox.deployments import _admission
from sandbox.modal_apps import ModalAppsError, ModalAppsService, create_router
from sandbox.web import app as web_app
from sandbox.web_app import create_app

from .support import PROFILES, FakeClient, store

pytestmark = pytest.mark.slow_sandbox


def client_for(service) -> TestClient:
    app = FastAPI()
    app.include_router(create_router(lambda: service))
    return TestClient(app)


class StubService:
    def __init__(self, *, view=None, refresh=None, stop=None):
        self.view_result = view
        self.refresh_result = refresh
        self.stop_result = stop
        self.stop_args = []

    def view(self):
        if isinstance(self.view_result, Exception):
            raise self.view_result
        return self.view_result

    def refresh(self):
        if isinstance(self.refresh_result, Exception):
            raise self.refresh_result
        return self.refresh_result

    def stop(self, profile, app_ids):
        self.stop_args.append((profile, app_ids))
        if isinstance(self.stop_result, Exception):
            raise self.stop_result
        return self.stop_result


def test_saved_read_and_refresh_return_views_with_no_store():
    view = {"groups": [{"profile": "alpha", "environment": "main", "available": False, "apps": [], "refreshed_at": None, "attempted_at": None, "error": None}]}
    refreshed = {"groups": [{"profile": "alpha", "environment": "main", "available": True, "apps": [], "refreshed_at": "t", "attempted_at": "t", "error": None}]}
    service = StubService(view=view, refresh=refreshed)
    client = client_for(service)

    saved = client.get("/api/modal-apps")
    refresh = client.post("/api/modal-apps/refresh")

    assert saved.status_code == 200 and saved.json() == view
    assert saved.headers["cache-control"] == "no-store"
    assert refresh.status_code == 200 and refresh.json() == refreshed
    assert refresh.headers["cache-control"] == "no-store"


@pytest.mark.parametrize(("error", "status", "detail"), [
    (ModalAppsError("Unknown Modal Profile.", status=404), 404, "Unknown Modal Profile."),
    (ModalAppsError("Send app_ids as a non-empty list of App IDs.", status=422), 422, "Send app_ids as a non-empty list of App IDs."),
    (ModalAppsError("Modal could not be reached. Try again.", status=503), 503, "Modal could not be reached. Try again."),
    (RuntimeError("raw token as-secret"), 503, "Modal Apps are temporarily unavailable."),
])
@pytest.mark.parametrize(("method", "path", "body"), [
    ("GET", "/api/modal-apps", None),
    ("POST", "/api/modal-apps/refresh", None),
    ("POST", "/api/modal-apps/stop", {"profile": "alpha", "app_ids": ["ap-1"]}),
])
def test_route_errors_map_to_fixed_statuses_and_no_store(error, status, detail, method, path, body):
    service = StubService(view=error, refresh=error, stop=error)
    client = client_for(service)

    response = client.request(method, path, json=body)

    assert response.status_code == status
    assert response.json() == {"detail": detail}
    assert response.headers["cache-control"] == "no-store"
    assert "as-secret" not in response.text


def test_stop_route_passes_profile_and_app_ids_and_returns_results_plus_groups():
    service = StubService(stop={"profile": "alpha", "results": [], "groups": []})
    client = client_for(service)

    response = client.post("/api/modal-apps/stop", json={"profile": "alpha", "app_ids": ["ap-1", "ap-2"]})

    assert response.status_code == 200
    assert response.json() == {"profile": "alpha", "results": [], "groups": []}
    assert service.stop_args == [("alpha", ["ap-1", "ap-2"])]
    assert response.headers["cache-control"] == "no-store"


@pytest.mark.parametrize("content", [
    "{",
    "[]",
    '"text"',
    '{"profile": "alpha", "app_ids": "ap-secret"}',
    '{"profile": "alpha", "app_ids": ["ap-secret-1"',
])
def test_malformed_stop_json_is_fixed_422_without_echoing_content(content):
    service = StubService(stop={"profile": "alpha", "results": [], "groups": []})
    client = client_for(service)

    response = client.post(
        "/api/modal-apps/stop",
        content=content,
        headers={"content-type": "application/json"},
    )

    assert response.status_code == 422
    assert response.headers["cache-control"] == "no-store"
    assert "ap-secret" not in response.text
    assert service.stop_args == []


def test_real_service_validation_through_routes_never_echoes_unknown_fields(tmp_path):
    service = ModalAppsService(
        store(tmp_path),
        profiles=lambda: PROFILES,
        client_for_profile=lambda profile: FakeClient(profile),
    )
    client = client_for(service)

    response = client.post("/api/modal-apps/stop", json={"profile": "ghost", "app_ids": ["ap-1"], "secret": "as-leak"})

    assert response.status_code == 404
    assert response.headers["cache-control"] == "no-store"
    assert "as-leak" not in response.text


def test_route_real_read_returns_configured_groups_without_modal_calls(tmp_path):
    service = ModalAppsService(
        store(tmp_path),
        profiles=lambda: {"alpha": {"environment": "main"}},
        client_for_profile=lambda profile: (_ for _ in ()).throw(AssertionError("GET must not contact Modal")),
        list_apps=lambda environment, client: (_ for _ in ()).throw(AssertionError("GET must not list Modal Apps")),
    )
    client = client_for(service)

    response = client.get("/api/modal-apps")

    assert response.status_code == 200
    assert response.json()["groups"][0]["profile"] == "alpha"
    assert response.json()["groups"][0]["available"] is False


def test_modal_apps_routes_require_dashboard_basic_auth_and_are_registered():
    paths = web_app.openapi()["paths"]
    assert set(paths["/api/modal-apps"]) >= {"get"}
    assert set(paths["/api/modal-apps/refresh"]) >= {"post"}
    assert set(paths["/api/modal-apps/stop"]) >= {"post"}

    auth = base64.b64encode(b"operator:password").decode()
    with patch.dict(os.environ, {"WEB_UI_USERNAME": "operator", "WEB_UI_PASSWORD": "password"}), \
            patch("sandbox.profiles.load_profiles_config", return_value={}):
        with TestClient(web_app) as client:
            unauthorized = client.get("/api/modal-apps")
            authorized = client.get("/api/modal-apps", headers={"Authorization": f"Basic {auth}"})
            refresh_unauthorized = client.post("/api/modal-apps/refresh")

    assert unauthorized.status_code == 401
    assert authorized.status_code == 200 and authorized.json() == {"groups": []}
    assert authorized.headers["cache-control"] == "no-store"
    assert refresh_unauthorized.status_code == 401


def test_get_modal_apps_is_read_only_but_refresh_and_stop_stay_gated(tmp_path, monkeypatch):
    assert _admission.is_read_only_http_request("GET", "/api/modal-apps") is True
    assert _admission.is_read_only_http_request("HEAD", "/api/modal-apps") is True
    assert _admission.is_read_only_http_request("POST", "/api/modal-apps") is False
    assert _admission.is_read_only_http_request("POST", "/api/modal-apps/refresh") is False
    assert _admission.is_read_only_http_request("POST", "/api/modal-apps/stop") is False

    factory_db = tmp_path / "maintenance.db"
    monkeypatch.setenv("FACTORY_MAINTENANCE_TRACKING", "1")
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "password")
    monkeypatch.setattr(_admission.local_tracker, "_store", lambda: FactoryStateStore(db_path=factory_db))
    _admission.local_tracker.reset()
    _admission.local_tracker.close_admission("deployment")
    auth = base64.b64encode(b"operator:password").decode()
    try:
        with patch("sandbox.profiles.load_profiles_config", return_value={}):
            app = create_app()
            with TestClient(app) as client:
                saved = client.get("/api/modal-apps", headers={"Authorization": f"Basic {auth}"})
                refresh = client.post("/api/modal-apps/refresh", headers={"Authorization": f"Basic {auth}"})
                stop = client.post(
                    "/api/modal-apps/stop",
                    json={"profile": "alpha", "app_ids": ["ap-1"]},
                    headers={"Authorization": f"Basic {auth}"},
                )
    finally:
        _admission.local_tracker.reset()
        _admission.local_tracker.open_admission("deployment")

    assert saved.status_code == 200
    assert refresh.status_code == 503 and refresh.headers["retry-after"] == "30"
    assert stop.status_code == 503 and stop.headers["retry-after"] == "30"
