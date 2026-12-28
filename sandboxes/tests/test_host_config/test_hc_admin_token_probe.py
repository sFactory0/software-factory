"""The Resource Plane admin-token check of the credential health panel: one read-only call, classified (ADR 0227).

The probe is tested at two seams. A scripted ``list_projects`` covers each classification, and a mocked HTTP transport
drives the real MCP client through the same answers, so the mapping from HTTP status and transport errors is exercised.
No test reaches a live Resource Plane.
"""

import json

import httpx
import pytest

from sandbox.db_host_client import ResourcePlaneAuthError
from sandbox.host_config._admin_token_probe import PROBE_TOOL, probe_admin_token

pytestmark = pytest.mark.slow_sandbox

TOKEN = "tok-SENTINEL-probe-5e21c0de"
DOMAIN = "plane.example.test"
BASE_URL = f"https://{DOMAIN}"


@pytest.fixture(autouse=True)
def configured(monkeypatch):
    for name in (
        "FACTORY_BACKEND_LOCAL",
        "FACTORY_CREDENTIAL_SOURCES",
        "APPS_BASE_DOMAIN",
        "RESOURCE_PLANE_DOMAIN",
        "RESOURCE_PLANE_URL",
        "DB_HOST_URL",
        "RESOURCE_PLANE_ADMIN_TOKEN",
        "RESOURCE_PLANE_TOKEN",
        "DB_HOST_TOKEN",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("RESOURCE_PLANE_DOMAIN", DOMAIN)
    monkeypatch.setenv("RESOURCE_PLANE_ADMIN_TOKEN", TOKEN)


def scripted(*outcome):
    """A ``list_projects`` double that records each call and replays one outcome: a return value or an exception."""
    calls = []

    def call(base_url, token, tool, arguments, *, timeout, client):
        calls.append({"base_url": base_url, "token": str(token), "tool": tool, "arguments": arguments})
        if outcome and isinstance(outcome[0], BaseException):
            raise outcome[0]
        return outcome[0] if outcome else {}

    call.calls = calls
    return call


def status_error(code: int) -> httpx.HTTPStatusError:
    request = httpx.Request("POST", f"{BASE_URL}/api/mcp")
    return httpx.HTTPStatusError("failed", request=request, response=httpx.Response(code, request=request))


def test_an_accepted_token_makes_exactly_one_list_projects_call_and_reports_accepted():
    call = scripted([])
    assert probe_admin_token(5.0, call=call) == ("accepted", "")
    assert len(call.calls) == 1
    assert call.calls[0]["tool"] == PROBE_TOOL == "list_projects"
    assert call.calls[0]["base_url"] == BASE_URL and call.calls[0]["arguments"] == {}


def test_a_refusal_by_the_server_after_authentication_still_means_the_token_is_accepted():
    call = scripted(RuntimeError(f"MCP tool 'list_projects' returned error: refused {TOKEN}"))
    state, detail = probe_admin_token(5.0, call=call)
    assert state == "accepted" and TOKEN not in detail


def test_a_rejected_token_is_named_without_its_value():
    call = scripted(ResourcePlaneAuthError("The value was read from the environment. It is not accepted."))
    state, detail = probe_admin_token(5.0, call=call)
    assert state == "rejected" and "not accepted" in detail


def test_an_unreachable_resource_plane_is_named_and_the_transport_message_is_not_forwarded():
    call = scripted(httpx.ConnectError(f"cannot connect with {TOKEN}"))
    state, detail = probe_admin_token(5.0, call=call)
    assert state == "unreachable"
    assert detail == f"cannot reach {BASE_URL} (ConnectError)."
    assert TOKEN not in detail


@pytest.mark.parametrize(
    "outcome, state",
    [
        (status_error(401), "unreachable"),
        (status_error(403), "rejected"),
        (status_error(503), "unreachable"),
        (ValueError("an answer that is not JSON"), "unreachable"),
    ],
)
def test_each_failure_status_is_classified_once(outcome, state):
    call = scripted(outcome)
    assert probe_admin_token(5.0, call=call)[0] == state


def test_without_a_token_nothing_is_called_and_the_check_is_not_checked(monkeypatch):
    monkeypatch.delenv("RESOURCE_PLANE_ADMIN_TOKEN")
    call = scripted([])
    state, detail = probe_admin_token(5.0, call=call)
    assert state == "not checked" and detail and call.calls == []


# The HTTP seam: the real MCP client, driven by a mocked transport.


def transport_client(handler):
    def respond(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/mcp"
        assert request.headers["authorization"] == f"Bearer {TOKEN}"
        assert json.loads(request.content)["params"]["name"] == PROBE_TOOL
        return handler(request)

    return httpx.Client(transport=httpx.MockTransport(respond))


@pytest.mark.parametrize(
    "handler, state",
    [
        (lambda request: httpx.Response(200, json={"result": {"content": [{"text": "[]"}]}}), "accepted"),
        (lambda request: httpx.Response(401, json={}), "rejected"),
        (lambda request: httpx.Response(403, json={}), "rejected"),
        (lambda request: httpx.Response(503, text="maintenance"), "unreachable"),
        (lambda request: httpx.Response(200, text="<html>not a plane</html>"), "unreachable"),
    ],
)
def test_the_real_client_maps_each_answer_of_the_resource_plane(handler, state):
    assert probe_admin_token(5.0, client=transport_client(handler))[0] == state


def test_a_connection_failure_through_the_real_client_is_unreachable_and_leaks_no_token():
    def refuse(request):
        raise httpx.ConnectError(f"refused with {TOKEN}")

    state, detail = probe_admin_token(5.0, client=transport_client(refuse))
    assert state == "unreachable" and TOKEN not in detail
