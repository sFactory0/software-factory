"""Tests for single-unit Resources Dashboard deployment in Deployment Backend."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import Mock

import pytest

from sandbox.deployment_host._store import DeploymentStore
from sandbox.resources_deploy import (
    ResourcesDeployRecord,
    execute_resources_deploy,
    redact_deploy_log_line,
    verify_resources_health,
)

COMMIT = "c" * 40
OLD_COMMIT = "d" * 40


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.delenv("GHCR_TOKEN", raising=False)
    monkeypatch.delenv("GHCR_USERNAME", raising=False)
    host_store = DeploymentStore(root_dir=tmp_path)
    host_store.set_submissions(True)
    host_store.set_enabled(True)
    return host_store


def _create_job(store: DeploymentStore, commit: str = COMMIT) -> ResourcesDeployRecord:
    rec = store.jobs("resources").create()
    return store.jobs("resources").update(rec.deploy_id, commit=commit, commit_short=commit[:7])


def _valid_config() -> dict[str, str]:
    return {
        "GH_TOKEN": "ghp_super_secret_token",
        "GH_ORG_NAME": "example",
        "WEB_UI_USERNAME": "operator",
        "WEB_UI_PASSWORD": "web-ui-password-secret",
        "FACTORY_HOST_SSH_HOST": "203.0.113.10",
        "FACTORY_HOST_SSH_PRIVATE_KEY": "-----BEGIN TEST KEY-----\nabc\n-----END TEST KEY-----",
        "APPS_BASE_DOMAIN": "apps.example.com",
        "CLOUDFLARE_DNS_API_TOKEN": "cf-dns-secret-token",
    }


def _fake_checkout(dest: Path, _commit: str, _values: dict[str, str]) -> Path:
    rp = dest / "resource-plane"
    rp.mkdir(parents=True)
    (rp / "deploy.sh").touch()
    (rp / "docker-compose.prod.yml").touch()
    return dest


def test_resources_deploy_mutual_exclusion(store):
    res = _create_job(store)
    assert res.deploy_id.startswith("res-")

    with pytest.raises(RuntimeError):
        store.jobs("resources").create()
    with pytest.raises(RuntimeError):
        store.jobs("dashboard").create()

    # Factory Docs deployments stay independent of Resources Dashboard deployments.
    docs = store.jobs("docs").create()
    assert docs.deploy_id.startswith("docs-")
    store.jobs("docs").update(docs.deploy_id, status="ready")

    store.jobs("resources").update(res.deploy_id, status="ready")
    dash = store.jobs("dashboard").create()
    assert dash.deploy_id.startswith("dash-")

    # Active dashboard deploy blocks resources deploy until terminal.
    with pytest.raises(RuntimeError):
        store.jobs("resources").create()
    store.jobs("dashboard").update(dash.deploy_id, status="ready")

    res2 = store.jobs("resources").create()
    assert res2.deploy_id != res.deploy_id


def test_upgrade_gate_blocks_resources_deploy(store):
    store.close_admission("deployment-backend-upgrade")
    with pytest.raises(RuntimeError):
        store.jobs("resources").create()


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
    assert store.jobs("resources").claim(rec.deploy_id, "first")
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
