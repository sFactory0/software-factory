"""Dashboard/backend compatibility contract and maintenance-safe usage route checks."""

from __future__ import annotations

import httpx
import pytest

from sandbox.deployments._compat import CONTRACT_PATHS, verify_dashboard_backend_contract, verify_usage_route

ORIGIN = "https://api.apps.example.com"
AUTH = ("operator", "secret")


def _response(status=200, payload=None):
    return httpx.Response(status, json=payload, request=httpx.Request("GET", ORIGIN))


def test_the_contract_checks_every_read_route_with_basic_auth():
    seen = []

    def get(url, **kwargs):
        seen.append((url, kwargs))
        return _response(200, {})

    verify_dashboard_backend_contract(ORIGIN, AUTH, get=get)

    assert [url for url, _ in seen] == [f"{ORIGIN}{path}" for path in CONTRACT_PATHS]
    assert all(kwargs["auth"] == AUTH for _, kwargs in seen)


def test_an_unexpected_contract_status_fails_and_names_the_path():
    def get(url, **kwargs):
        if url.endswith("/api/sandboxes"):
            return _response(503)
        return _response(200, {})

    with pytest.raises(RuntimeError, match=r"/api/sandboxes \(HTTP 503\)"):
        verify_dashboard_backend_contract(ORIGIN, AUTH, get=get)


def test_usage_route_check_reads_the_public_status_route():
    verify_usage_route(ORIGIN, AUTH, get=lambda url, **kwargs: _response(200, {"ok": True}))


def test_usage_route_check_fails_when_the_login_gate_or_a_bad_route_answers():
    with pytest.raises(RuntimeError, match="Public usage route check failed"):
        verify_usage_route(ORIGIN, AUTH, get=lambda url, **kwargs: _response(401))


def test_usage_route_check_rejects_non_json():
    with pytest.raises(RuntimeError, match="invalid JSON"):
        verify_usage_route(ORIGIN, AUTH, get=lambda url, **kwargs: httpx.Response(
            200, text="<html>login</html>", request=httpx.Request("GET", ORIGIN),
        ))
