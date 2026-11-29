"""Tests for single-unit Resources Dashboard deployment in Deployment Backend."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
from unittest.mock import Mock, patch

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
import pytest

from sandbox.dashboard_self_deploy import DashboardDeployConflictError
from sandbox.deployments._state import DeploymentState
from sandbox.resources_deploy import (
    ResourcesDeployConflictError,
    ResourcesDeployRecord,
    execute_resources_deploy,
    redact_deploy_log_line,
    resources_deploy_router,
    verify_resources_health,
)
from sandbox.web import check_authentication

COMMIT = "c" * 40
OLD_COMMIT = "d" * 40


@pytest.fixture
def store(tmp_path):
    return DeploymentState(root_dir=tmp_path)


def _create_job(store: DeploymentState, commit: str = COMMIT) -> ResourcesDeployRecord:
    rec = store.create_resources_deploy()
    return store.update_resources_deploy(rec.deploy_id, commit=commit, commit_short=commit[:7])


def _valid_config() -> dict[str, str]:
    return {
        "GH_TOKEN": "ghp_super_secret_token",
        "GH_ORG_NAME": "example",
        "WEB_UI_USERNAME": "operator",
        "WEB_UI_PASSWORD": "web-ui-password-secret",
        "RESOURCE_PLANE_SSH_HOST": "203.0.113.10",
        "RESOURCE_PLANE_SSH_PRIVATE_KEY": "-----BEGIN TEST KEY-----\nabc\n-----END TEST KEY-----",
        "APPS_BASE_DOMAIN": "apps.example.com",
        "CLOUDFLARE_DNS_API_TOKEN": "cf-dns-secret-token",
    }


def _fake_checkout(dest: Path, _commit: str, _values: dict[str, str]) -> Path:
    rp = dest / "resource-plane"
    rp.mkdir(parents=True)
    (rp / "deploy.sh").touch()
    (rp / "docker-compose.prod.yml").touch()
    return dest


def test_resources_deploy_stale_timeout_and_mutual_exclusion(store):
    res = _create_job(store)
    assert res.deploy_id.startswith("res-")

    with pytest.raises(ResourcesDeployConflictError):
        store.create_resources_deploy()
    with pytest.raises(DashboardDeployConflictError):
        store.create_dashboard_deploy()

    # Factory Docs deployments stay independent of Resources Dashboard deployments.
    docs = store.create_docs_deploy()
    assert docs.deploy_id.startswith("docs-")
    store.update_docs_deploy(docs.deploy_id, status="ready")

    # Active non-stale resources deploy blocks upgrade.
    with pytest.raises(RuntimeError, match="Wait for deployment"):
        store.begin_upgrade()

    # Stale resources deploy (>20 minutes old) unblocks new resources and dashboard deploys.
    stale_ts = (datetime.now(timezone.utc) - timedelta(minutes=25)).isoformat()
    store.update_resources_deploy(res.deploy_id, status="building", updated_at=stale_ts)
    dash = store.create_dashboard_deploy()
    assert dash.deploy_id.startswith("dash-")

    # Active dashboard deploy blocks resources deploy until terminal.
    with pytest.raises(ResourcesDeployConflictError, match="Factory Dashboard"):
        store.create_resources_deploy()
    store.update_dashboard_deploy(dash.deploy_id, status="ready")

    res2 = store.create_resources_deploy()
    assert res2.deploy_id != res.deploy_id


def test_upgrade_gate_blocks_resources_deploy(store):
    store.begin_upgrade()
    with pytest.raises(ResourcesDeployConflictError, match="upgraded"):
        store.create_resources_deploy()


def test_redact_deploy_log_line_masks_secrets_and_banner():
    assert "[redacted]" in redact_deploy_log_line("using web-ui-password-secret here", ["web-ui-password-secret"])
    assert redact_deploy_log_line("  Postgres Password:     pg-secret-123") == "  Postgres Password:     [redacted]"
    assert redact_deploy_log_line("  MCP Bearer Token:      tok-12345") == "  MCP Bearer Token:      [redacted]"


def test_execute_resources_deploy_success_preserves_admission_and_redacts_logs(store):
    rec = _create_job(store)
    calls: dict[str, object] = {}

    def fake_deploy(cfg, *, stream=False, timeout=900, env_vars=None):
        calls["remote_dir"] = cfg.remote_dir
        calls["env_vars"] = env_vars
        return 0, "Building...\n  Postgres Password:     super-pg-pw\n  MCP Bearer Token:      super-mcp-tok\n"

    def fake_caddy(cfg, slug, fqdn, upstream, **kwargs):
        calls["caddy"] = (slug, fqdn, upstream, kwargs.get("base_domain"))
        return True, "Configured wildcard Caddy route"

    def fake_health(target_url, commit):
        calls["health"] = (target_url, commit)

    result = execute_resources_deploy(
        rec.deploy_id,
        store,
        config_fn=_valid_config,
        checkout_fn=_fake_checkout,
        verify_health_fn=fake_health,
        ssh_check_fn=lambda _cfg: True,
        docker_check_fn=lambda _cfg: (True, "Docker OK"),
        remote_env_exists_fn=lambda _cfg: True,
        sync_fn=lambda _cfg, source_dir=None: True,
        remote_deploy_fn=fake_deploy,
        caddy_route_fn=fake_caddy,
        compose_logs_fn=lambda *_args, **_kwargs: [],
        ensure_images_fn=lambda *_a, **_kw: {
            "RESOURCES_WEB_IMAGE": f"ghcr.io/example/software-factory-resources-web:sha-{COMMIT}"
        },
    )
    assert result.status == "ready"
    assert result.target_url == "https://resources.apps.example.com"
    assert calls["remote_dir"] == "/opt/resource-plane"
    assert calls["env_vars"] == {
        "WEB_UI_USERNAME": "operator",
        "WEB_UI_PASSWORD": "web-ui-password-secret",
        "NEXT_PUBLIC_RESOURCES_COMMIT": COMMIT,
        "GHCR_TOKEN": "ghp_super_secret_token",
        "RESOURCES_WEB_IMAGE": f"ghcr.io/example/software-factory-resources-web:sha-{COMMIT}",
    }
    assert calls["caddy"] == ("resource-plane", "resources.apps.example.com", "resources-web:3000", "apps.example.com")
    assert calls["health"] == ("https://resources.apps.example.com", COMMIT)
    assert store.admission_status()["owner"] is None
    joined = "\n".join(result.logs)
    assert "super-pg-pw" not in joined
    assert "super-mcp-tok" not in joined
    assert "web-ui-password-secret" not in joined


def test_execute_resources_deploy_requires_bootstrap_env_and_surfaces_logs_on_failure(store):
    rec = _create_job(store)
    failed_env = execute_resources_deploy(
        rec.deploy_id,
        store,
        config_fn=_valid_config,
        checkout_fn=_fake_checkout,
        ssh_check_fn=lambda _cfg: True,
        docker_check_fn=lambda _cfg: (True, "Docker OK"),
        remote_env_exists_fn=lambda _cfg: False,
        compose_logs_fn=lambda *_args, **_kwargs: [],
    )
    assert failed_env.status == "failed"
    assert "modal-sandbox infra deploy" in (failed_env.error or "")

    rec2 = _create_job(store)
    failed_health = execute_resources_deploy(
        rec2.deploy_id,
        store,
        config_fn=_valid_config,
        checkout_fn=_fake_checkout,
        verify_health_fn=lambda _url, _commit: (_ for _ in ()).throw(RuntimeError("resources_commit mismatch")),
        ssh_check_fn=lambda _cfg: True,
        docker_check_fn=lambda _cfg: (True, "Docker OK"),
        remote_env_exists_fn=lambda _cfg: True,
        sync_fn=lambda _cfg, source_dir=None: True,
        remote_deploy_fn=lambda *_args, **_kwargs: (0, "ok"),
        caddy_route_fn=lambda *_args, **_kwargs: (True, "Caddy ok"),
        compose_logs_fn=lambda *_args, **_kwargs: ["web-1 | error starting server"],
        ensure_images_fn=lambda *_a, **_kw: {
            "RESOURCES_WEB_IMAGE": f"ghcr.io/example/software-factory-resources-web:sha-{COMMIT}"
        },
    )
    assert failed_health.status == "failed"
    assert "resources_commit mismatch" in (failed_health.error or "")
    assert "web-1 | error starting server" in failed_health.logs


def test_duplicate_worker_claim_does_not_reexecute(store):
    rec = _create_job(store)
    assert store.claim_resources_deployment(rec.deploy_id, "first")
    cfg_mock = Mock()
    result = execute_resources_deploy(rec.deploy_id, store, config_fn=cfg_mock)
    cfg_mock.assert_not_called()
    assert result.deploy_id == rec.deploy_id


def test_verify_resources_health_checks_commit_and_services():
    responses = [
        Mock(
            raise_for_status=lambda: None,
            json=lambda: {
                "resources_commit": OLD_COMMIT,
                "postgres": {"status": "healthy"},
                "seaweedfs": {"status": "healthy"},
            },
        ),
        Mock(
            raise_for_status=lambda: None,
            json=lambda: {
                "resources_commit": COMMIT,
                "postgres": {"status": "healthy"},
                "seaweedfs": {"status": "healthy"},
            },
        ),
    ]
    ticks = iter([0.0, 1.0, 2.0])
    verify_resources_health(
        "https://resources.apps.example.com",
        COMMIT,
        timeout_seconds=10.0,
        http_get=lambda *_args, **_kwargs: responses.pop(0),
        clock=lambda: next(ticks),
        sleep=lambda _s: None,
    )

    unhealthy = Mock(
        raise_for_status=lambda: None,
        json=lambda: {
            "resources_commit": COMMIT,
            "postgres": {"status": "starting"},
            "seaweedfs": {"status": "healthy"},
        },
    )
    bad_ticks = iter([0.0, 20.0])
    with pytest.raises(RuntimeError, match="starting"):
        verify_resources_health(
            "https://resources.apps.example.com",
            COMMIT,
            timeout_seconds=10.0,
            http_get=lambda *_args, **_kwargs: unhealthy,
            clock=lambda: next(bad_ticks),
            sleep=lambda _s: None,
        )


def test_resources_api_routes_queue_conflict_and_status(store, monkeypatch):
    from sandbox import resources_deploy

    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "password")
    monkeypatch.setattr(resources_deploy, "_store", lambda: store)
    monkeypatch.setattr(resources_deploy, "configuration", _valid_config)
    monkeypatch.setattr(resources_deploy, "resolve_main", lambda _cfg: COMMIT)

    app = FastAPI()
    app.include_router(resources_deploy_router, dependencies=[Depends(check_authentication)])
    client = TestClient(app)

    assert client.post("/api/resources/deploy").status_code == 401
    assert client.get("/api/resources/deploy", auth=("operator", "password")).json() == {"deploy": None}

    with patch("sandbox.resources_deploy.modal.Function.from_name") as worker:
        created = client.post("/api/resources/deploy", auth=("operator", "password"))
        assert created.status_code == 202
        body = created.json()
        assert body["commit"] == COMMIT
        assert body["commit_short"] == COMMIT[:7]
        worker.return_value.spawn.assert_called_once_with(body["deploy_id"])

        conflict = client.post("/api/resources/deploy", auth=("operator", "password"))
        assert conflict.status_code == 409

    latest = client.get("/api/resources/deploy", auth=("operator", "password"))
    assert latest.status_code == 200
    assert latest.json()["deploy"]["deploy_id"] == body["deploy_id"]

    by_id = client.get(f"/api/resources/deploy/{body['deploy_id']}", auth=("operator", "password"))
    assert by_id.status_code == 200
    assert by_id.json()["commit"] == COMMIT

    assert client.get("/api/resources/deploy/missing-id", auth=("operator", "password")).status_code == 404
