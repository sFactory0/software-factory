"""The credential health routes (ADR 0227): status only, one Resource Plane call on Refresh, no value in any response."""

import httpx
import pytest
from fastapi.testclient import TestClient

from sandbox.apps._store import set_default_store
from sandbox.db_host_client import ResourcePlaneAuthError
from sandbox.host_config._credential_health_routes import PROBE_TIMEOUT_SECONDS
from sandbox.host_key import PinStatus
from sandbox.web import create_app

pytestmark = pytest.mark.slow_sandbox

URL = "/api/host-config/credential-health"
TOKEN = "tok-saved-admin-9b2f0c7e4d1a"
DOMAIN = "plane.example.test"
ITEM_KEYS = {"group", "label", "state", "ok", "origin", "probe"}


@pytest.fixture
def client(config, monkeypatch):
    set_default_store(config.store)
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "private-password")
    # A Factory Backend process: the saved Connections answer presence, and the admin token is read from them.
    monkeypatch.setenv("FACTORY_BACKEND_LOCAL", "1")
    monkeypatch.delenv("FACTORY_MAINTENANCE_TRACKING", raising=False)
    # The host-key line reads the Factory Config Store, which a test must not open; the pin is stubbed.
    monkeypatch.setattr(
        "sandbox.host_config._credential_health_routes.pin_status_fn",
        lambda host, port: PinStatus("local"),
    )
    with TestClient(create_app()) as client:
        client.auth = ("operator", "private-password")
        client.config = config
        yield client
    set_default_store(None)


def recorder(monkeypatch, failure=None):
    """Replaces the Resource Plane call: records each call, and raises ``failure`` when one is given."""
    calls = []

    def fake(base_url, token, tool, arguments, *, timeout=None, client=None):
        calls.append({"base_url": base_url, "token": str(token), "tool": tool, "timeout": timeout})
        if failure is not None:
            raise failure
        return {}

    monkeypatch.setattr("sandbox.db_host_client.call_mcp_tool", fake)
    return calls


def save_connection(config):
    config.save("resource_plane_domain", DOMAIN)
    config.save("resource_plane_admin_token", TOKEN)


def by_label(response):
    return {item["label"]: item for item in response.json()["items"]}


def test_every_route_requires_basic_auth_and_calls_nothing_without_it(client, monkeypatch):
    calls = recorder(monkeypatch)
    save_connection(client.config)
    client.auth = None
    assert client.get(URL).status_code == 401
    assert client.post(f"{URL}/refresh").status_code == 401
    assert calls == []


def test_the_status_is_local_reports_the_saved_admin_token_and_returns_no_value(client, monkeypatch):
    calls = recorder(monkeypatch)
    save_connection(client.config)
    response = client.get(URL)
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    assert calls == [], "a page load must not contact the Resource Plane"
    body = response.json()
    assert body["probe_run"] is False and body["needs_attention"] >= 1
    admin = by_label(response)["RESOURCE_PLANE_ADMIN_TOKEN"]
    assert admin == {
        "group": "Resource Plane",
        "label": "RESOURCE_PLANE_ADMIN_TOKEN",
        "state": "set",
        "ok": True,
        "origin": "saved",
        "probe": "not-run",
    }
    assert by_label(response)["RESOURCE_PLANE_DOMAIN"]["origin"] == "saved"
    assert {key for item in body["items"] for key in item} == ITEM_KEYS
    assert TOKEN not in response.text and "hint" not in response.text and "value" not in response.text


def test_a_refresh_makes_exactly_one_read_only_call_with_the_saved_token(client, monkeypatch):
    calls = recorder(monkeypatch)
    save_connection(client.config)
    response = client.post(f"{URL}/refresh")
    assert response.status_code == 200 and response.json()["probe_run"] is True
    assert [call["tool"] for call in calls] == ["list_projects"]
    assert calls[0]["token"] == TOKEN and calls[0]["timeout"] == PROBE_TIMEOUT_SECONDS
    admin = by_label(response)["RESOURCE_PLANE_ADMIN_TOKEN"]
    assert admin["probe"] == "accepted" and admin["state"] == "set" and admin["ok"] is True
    assert TOKEN not in response.text


@pytest.mark.parametrize(
    "failure, probe",
    [
        (ResourcePlaneAuthError(f"the token {TOKEN} was refused"), "rejected"),
        (httpx.ConnectError(f"refused with {TOKEN}"), "unreachable"),
        (RuntimeError(f"tool error that repeats {TOKEN}"), "accepted"),
    ],
)
def test_each_classified_failure_is_one_fixed_state_and_its_text_stays_out_of_the_response(client, monkeypatch, failure, probe):
    recorder(monkeypatch, failure)
    save_connection(client.config)
    response = client.post(f"{URL}/refresh")
    assert response.status_code == 200
    assert by_label(response)["RESOURCE_PLANE_ADMIN_TOKEN"]["probe"] == probe
    assert TOKEN not in response.text and "refused" not in response.text and "tool error" not in response.text


def test_an_http_error_from_the_resource_plane_is_unreachable_and_leaks_no_text(client, monkeypatch):
    request = httpx.Request("POST", f"https://{DOMAIN}/api/mcp")
    failure = httpx.HTTPStatusError(f"503 for {TOKEN}", request=request, response=httpx.Response(503, request=request))
    recorder(monkeypatch, failure)
    save_connection(client.config)
    response = client.post(f"{URL}/refresh")
    assert by_label(response)["RESOURCE_PLANE_ADMIN_TOKEN"]["probe"] == "unreachable"
    assert TOKEN not in response.text and "503" not in response.text


def test_an_unexpected_failure_is_a_generic_503_that_carries_no_text(client, monkeypatch):
    recorder(monkeypatch, KeyError(TOKEN))
    save_connection(client.config)
    response = client.post(f"{URL}/refresh")
    assert response.status_code == 503
    assert response.json() == {"detail": "Credential status is temporarily unavailable."}
    assert TOKEN not in response.text


def test_without_a_saved_token_the_refresh_reports_not_checked_and_calls_nothing(client, monkeypatch):
    calls = recorder(monkeypatch)
    client.config.save("resource_plane_domain", DOMAIN)
    response = client.post(f"{URL}/refresh")
    assert calls == []
    assert by_label(response)["RESOURCE_PLANE_ADMIN_TOKEN"] == {
        "group": "Resource Plane",
        "label": "RESOURCE_PLANE_ADMIN_TOKEN",
        "state": "unset",
        "ok": False,
        "origin": None,
        "probe": "not-checked",
    }


def test_inside_the_backend_a_saved_value_takes_precedence_over_the_environment(client, monkeypatch):
    monkeypatch.setenv("RESOURCE_PLANE_ADMIN_TOKEN", "environment-value-never-shown")
    save_connection(client.config)
    response = client.get(URL)
    assert by_label(response)["RESOURCE_PLANE_ADMIN_TOKEN"]["origin"] == "saved"
    assert "environment-value-never-shown" not in response.text
