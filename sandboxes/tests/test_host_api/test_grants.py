"""Host API origin, Caddy route, grant, and direct-transfer authentication coverage."""

from __future__ import annotations

import time

import pytest
from fastapi import APIRouter, Depends, FastAPI
from fastapi.testclient import TestClient

from sandbox import secrets_store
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
from sandbox.host_api import _grants
from sandbox.host_api._grants import direct_route_allowed
from sandbox.host_api._origin import host_api_domain, validate_host_api_origin
from sandbox.host_api._routes import create_router
from sandbox.environment_records import _record_routes
from sandbox.deployments._admission import is_read_only_http_request
from sandbox.web_app import create_app, dashboard_origins

pytestmark = pytest.mark.slow_sandbox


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


def test_caddy_route_serves_the_factory_backend_from_one_origin(monkeypatch):
    # Ambient operator settings must not change the default upstreams under test (issue #880, S1).
    monkeypatch.delenv("SANDBOX_DASHBOARD_UPSTREAM", raising=False)
    content = render_host_api_route("https://api.apps.example.com")
    assert HOST_API_APP_SLUG == "factory-host-api"
    assert "@factory_host_api host api.apps.example.com" in content
    assert "/deployment-api" not in content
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
    assert not direct_route_allowed("GET", "/api/drive-backup/archives/a/download")
    assert not direct_route_allowed("POST", "/api/drive-backup/restore/upload")
    assert direct_route_allowed("GET", "/api/sandbox-launches/abc/events")
    assert direct_route_allowed("GET", "/api/sandbox-launches/abc/stream")
    assert direct_route_allowed("GET", "/api/docker-launches/abc/stream")
    assert direct_route_allowed("GET", "/api/modal-launches/abc/events")
    assert direct_route_allowed("GET", "/api/modal-launches/abc/stream")
    assert direct_route_allowed("POST", "/api/sandboxes/stream")
    assert direct_route_allowed("GET", "/api/t3-usage/bundle")
    assert not direct_route_allowed("POST", "/api/t3-usage/bundle")
    assert not direct_route_allowed("PUT", "/api/t3-usage/bundle")
    assert not direct_route_allowed("GET", "/api/t3-usage/bundle/extra")
    assert not direct_route_allowed("GET", "/api/t3-usage/manifest")
    assert not direct_route_allowed("GET", "/api/settings")
    assert not direct_route_allowed("POST", "/api/project-records/import")


def test_drive_backup_routes_and_admission_entries_are_removed():
    assert not [path for path in create_app().openapi()["paths"] if path.startswith("/api/drive-backup")]
    for path in ("/api/drive-backup/status", "/api/drive-backup/archives"):
        assert not is_read_only_http_request("GET", path)
        assert not direct_route_allowed("GET", path)


def test_a_validly_signed_grant_for_retire_env_is_refused_before_its_handler(monkeypatch):
    # mint_grant never signs a grant for this route, so sign one with the real secret while the allowlist is lifted
    # for that call alone. Verification keeps the real allowlist and must refuse the token before the handler runs.
    # The retire-env handler asks secrets_store.enabled() only after its sandbox_scope refusal, so the spy shows entry.
    monkeypatch.delenv("FACTORY_HOST_GRANT_SECRET", raising=False)
    monkeypatch.setenv("WEB_UI_PASSWORD", "secret")
    route = "/api/project-records/retire-env"
    with monkeypatch.context() as signer:
        signer.setattr(_grants, "direct_route_allowed", lambda method, path: True)
        token, _expires = mint_grant(grant_secret({"WEB_UI_PASSWORD": "secret"}), "POST", route)

    handler_entries: list[bool] = []

    def enabled_spy(*_args, **_kwargs) -> bool:
        handler_entries.append(True)
        return False

    monkeypatch.setattr(secrets_store, "enabled", enabled_spy)
    guarded = APIRouter(dependencies=[Depends(check_authentication)])
    guarded.include_router(_record_routes.router)
    app = FastAPI()
    app.include_router(guarded)

    response = TestClient(app).post(route, headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 401
    assert response.json() == {"detail": "This route is not a direct-transfer route."}
    assert handler_entries == []


def test_grant_binds_method_path_and_expiry():
    secret = grant_secret({"WEB_UI_PASSWORD": "secret"})
    token, expires = mint_grant(
        secret, "GET", "/api/t3-usage/bundle?ignored=1", ttl_seconds=30, now=100,
    )
    assert expires == 130
    assert verify_grant(secret, token, "GET", "/api/t3-usage/bundle", now=129)
    with pytest.raises(HostGrantError, match="does not cover"):
        verify_grant(secret, token, "POST", "/api/t3-usage/bundle", now=129)
    with pytest.raises(HostGrantError, match="expired"):
        verify_grant(secret, token, "GET", "/api/t3-usage/bundle", now=130)
    with pytest.raises(HostGrantError):
        verify_grant(secret, token + "x", "GET", "/api/t3-usage/bundle", now=129)
    with pytest.raises(HostGrantError):
        mint_grant(secret, "GET", "/api/settings")


def test_host_grant_route_and_direct_authentication(monkeypatch):
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "secret")
    monkeypatch.setenv("APPS_BASE_DOMAIN", "apps.example.com")

    direct = APIRouter(dependencies=[Depends(check_authentication)])

    @direct.get("/api/t3-usage/bundle")
    def bundle():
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
        json={"method": "GET", "path": "/api/t3-usage/bundle"},
        auth=("operator", "secret"),
    )
    assert minted.status_code == 200, minted.text
    body = minted.json()
    assert body["origin"] == "https://api.apps.example.com"
    assert client.get(
        "/api/t3-usage/bundle",
        headers={"Authorization": f"Bearer {body['token']}"},
    ).status_code == 200
    assert client.get(
        "/api/t3-usage/bundle", params={"grant": body["token"]},
    ).status_code == 200

    expired = mint_grant(grant_secret({"WEB_UI_PASSWORD": "secret"}), "GET",
                         "/api/t3-usage/bundle", ttl_seconds=1,
                         now=time.time() - 10)[0]
    rejected = client.get(
        "/api/t3-usage/bundle",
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
        "https://staging.apps.example.com",
    ]
    monkeypatch.delenv("FACTORY_DASHBOARD_ORIGINS")
    monkeypatch.delenv("APPS_BASE_DOMAIN")
    assert dashboard_origins() == []


def test_cors_preflight_allows_standard_headers_and_refuses_removed_backup_headers(monkeypatch):
    monkeypatch.setenv("FACTORY_DASHBOARD_ORIGINS", "https://dashboard.example")
    monkeypatch.delenv("APPS_BASE_DOMAIN", raising=False)
    client = TestClient(create_app())
    origin = "https://dashboard.example"
    preflight = client.options(
        "/api/t3-usage/bundle",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "authorization,content-type",
        },
    )
    assert preflight.status_code == 200
    assert preflight.headers.get("access-control-allow-origin") == origin
    assert "access-control-allow-credentials" not in preflight.headers
    allowed = {
        item.strip().lower()
        for item in preflight.headers.get("access-control-allow-headers", "").split(",")
    }
    assert {"authorization", "content-type"} <= allowed
    assert not {"x-backup-filename", "x-backup-passphrase"} & allowed
    refused = client.options(
        "/api/t3-usage/bundle",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "x-backup-filename,x-backup-passphrase",
        },
    )
    assert refused.status_code == 400
    assert "x-backup" not in refused.headers.get("access-control-allow-headers", "").lower()


def test_cors_preflight_refuses_a_disallowed_origin(monkeypatch):
    monkeypatch.setenv("FACTORY_DASHBOARD_ORIGINS", "https://dashboard.example")
    monkeypatch.delenv("APPS_BASE_DOMAIN", raising=False)
    client = TestClient(create_app())
    denied = client.options(
        "/api/t3-usage/bundle",
        headers={
            "Origin": "https://evil.example",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "authorization,content-type",
        },
    )
    assert "access-control-allow-origin" not in denied.headers


def test_cors_preflight_allows_authorization(monkeypatch):
    monkeypatch.setenv("FACTORY_DASHBOARD_ORIGINS", "https://dashboard.example")
    monkeypatch.delenv("APPS_BASE_DOMAIN", raising=False)
    client = TestClient(create_app())
    origin = "https://dashboard.example"
    allowed = client.options(
        "/api/t3-usage/bundle",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "authorization",
        },
    )
    assert allowed.status_code == 200
    assert allowed.headers.get("access-control-allow-origin") == origin
    assert "authorization" in allowed.headers.get("access-control-allow-headers", "").lower()
