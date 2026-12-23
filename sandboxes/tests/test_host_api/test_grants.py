"""Host API origin, Caddy route, grant, and direct-transfer authentication coverage."""

from __future__ import annotations

import time

import pytest
from fastapi import APIRouter, Depends, FastAPI
from fastapi.testclient import TestClient

from sandbox._auth import check_authentication
from sandbox.host_api import (
    HOST_API_APP_SLUG,
    HostGrantError,
    grant_secret,
    mint_grant,
    render_host_api_route,
    render_preview_api_route,
    resolve_host_api_origin,
    verify_grant,
)
from sandbox.host_api._grants import direct_route_allowed
from sandbox.host_api._origin import host_api_domain, validate_host_api_origin
from sandbox.host_api._routes import create_router
from sandbox.web_app import dashboard_origins


def test_host_api_origin_prefers_explicit_and_validates_default():
    assert resolve_host_api_origin(
        "apps.example.com",
        env={"FACTORY_HOST_API_ORIGIN": "https://edge.example.net/"},
    ) == "https://edge.example.net"
    assert resolve_host_api_origin(
        "apps.example.com", env={"APPS_BASE_DOMAIN": "apps.example.com"},
    ) == "https://api.apps.example.com"
    assert host_api_domain("https://api.apps.example.com") == "api.apps.example.com"


@pytest.mark.parametrize(
    "raw",
    ["http://api.example.com", "https://api.example.com/path", "https://user:pw@api.example.com"],
)
def test_host_api_origin_refuses_unsafe_values(raw):
    with pytest.raises(ValueError):
        validate_host_api_origin(raw)


def test_caddy_route_serves_both_backends_from_one_origin():
    content = render_host_api_route("https://api.apps.example.com")
    assert HOST_API_APP_SLUG == "factory-host-api"
    assert "@factory_host_api host api.apps.example.com" in content
    assert "path /deployment-api/*" in content
    assert "uri strip_prefix /deployment-api" in content
    assert "reverse_proxy deployment-backend-api:8000" in content
    assert "reverse_proxy factory-backend:8000" in content
    assert "flush_interval -1" in content


def test_preview_api_route_serves_api_paths_without_a_basic_gate():
    content = render_preview_api_route("apps.example.com")
    assert "host preview-api.apps.example.com" in content
    assert "path /api/* /launch* /snapshot* /health" in content
    assert "reverse_proxy factory-staging-backend:8000" in content
    assert "flush_interval -1" in content
    assert 'respond "Not Found" 404' in content
    assert "basicauth" not in content.lower()
    with pytest.raises(ValueError):
        render_preview_api_route("not a domain")


def test_only_bulk_and_stream_routes_are_grantable():
    assert direct_route_allowed("GET", "/api/drive-backup/archives/a/download")
    assert direct_route_allowed("POST", "/api/drive-backup/restore/upload")
    assert direct_route_allowed("GET", "/api/sandbox-launches/abc/events")
    assert direct_route_allowed("GET", "/api/sandbox-launches/abc/stream")
    assert direct_route_allowed("GET", "/api/docker-launches/abc/stream")
    assert direct_route_allowed("GET", "/api/modal-launches/abc/events")
    assert direct_route_allowed("GET", "/api/modal-launches/abc/stream")
    assert direct_route_allowed("POST", "/api/sandboxes/stream")
    assert not direct_route_allowed("GET", "/api/settings")
    assert not direct_route_allowed("POST", "/api/projects")
    assert not direct_route_allowed("GET", "/api/drive-backup/archives/a/download/extra")


def test_grant_binds_method_path_and_expiry():
    secret = grant_secret({"WEB_UI_PASSWORD": "secret"})
    token, expires = mint_grant(
        secret, "GET", "/api/drive-backup/archives/a/download?ignored=1", ttl_seconds=30, now=100,
    )
    assert expires == 130
    assert verify_grant(secret, token, "GET", "/api/drive-backup/archives/a/download", now=129)
    with pytest.raises(HostGrantError, match="does not cover"):
        verify_grant(secret, token, "POST", "/api/drive-backup/archives/a/download", now=129)
    with pytest.raises(HostGrantError, match="expired"):
        verify_grant(secret, token, "GET", "/api/drive-backup/archives/a/download", now=130)
    with pytest.raises(HostGrantError):
        verify_grant(secret, token + "x", "GET", "/api/drive-backup/archives/a/download", now=129)
    with pytest.raises(HostGrantError):
        mint_grant(secret, "GET", "/api/settings")


def test_host_grant_route_and_direct_authentication(monkeypatch):
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "secret")
    monkeypatch.setenv("APPS_BASE_DOMAIN", "apps.example.com")

    direct = APIRouter(dependencies=[Depends(check_authentication)])

    @direct.get("/api/drive-backup/archives/a/download")
    def download():
        return {"ok": True}

    app = FastAPI()
    app.include_router(create_router())
    app.include_router(direct)
    client = TestClient(app)

    denied = client.post(
        "/api/host-grants", json={"method": "GET", "path": "/api/settings"},
        auth=("operator", "secret"),
    )
    assert denied.status_code == 403

    minted = client.post(
        "/api/host-grants",
        json={"method": "GET", "path": "/api/drive-backup/archives/a/download"},
        auth=("operator", "secret"),
    )
    assert minted.status_code == 200, minted.text
    body = minted.json()
    assert body["origin"] == "https://api.apps.example.com"
    assert client.get(
        "/api/drive-backup/archives/a/download",
        headers={"Authorization": f"Bearer {body['token']}"},
    ).status_code == 200
    assert client.get(
        "/api/drive-backup/archives/a/download", params={"grant": body["token"]},
    ).status_code == 200

    expired = mint_grant(grant_secret({"WEB_UI_PASSWORD": "secret"}), "GET",
                         "/api/drive-backup/archives/a/download", ttl_seconds=1,
                         now=time.time() - 10)[0]
    rejected = client.get(
        "/api/drive-backup/archives/a/download",
        headers={"Authorization": f"Bearer {expired}"},
    )
    assert rejected.status_code == 401


def test_dashboard_origins_are_exact_and_never_wildcarded(monkeypatch):
    monkeypatch.setenv("APPS_BASE_DOMAIN", "apps.example.com")
    monkeypatch.setenv("FACTORY_DASHBOARD_ORIGINS", "https://preview-1.vercel.app, http://localhost:3000")
    assert dashboard_origins() == [
        "https://preview-1.vercel.app",
        "http://localhost:3000",
        "https://apps.example.com",
        "https://deploy.apps.example.com",
        "https://staging.apps.example.com",
    ]
    monkeypatch.delenv("FACTORY_DASHBOARD_ORIGINS")
    monkeypatch.delenv("APPS_BASE_DOMAIN")
    assert dashboard_origins() == []
