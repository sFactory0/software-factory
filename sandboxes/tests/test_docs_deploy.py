"""Factory Docs build helpers, direct publish flow, and the `infra docs` CLI."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from sandbox import docs_deploy, host_operations
from sandbox.docs_deploy import (
    build_docs_site,
    execute_docs_publish,
    publish_docs_to_cloudflare,
    write_deploy_info_json,
)

pytestmark = pytest.mark.slow_sandbox

COMMIT = "a" * 40


def test_write_deploy_info_json(tmp_path):
    site_dir = tmp_path / "site"
    site_dir.mkdir(parents=True)
    info_path = write_deploy_info_json(
        site_dir, commit=COMMIT, commit_short=COMMIT[:7], deployed_at="2026-11-27T12:00:00Z",
    )
    assert json.loads(info_path.read_text()) == {
        "commit": COMMIT, "commit_short": COMMIT[:7], "deployed_at": "2026-11-27T12:00:00Z",
    }


@patch("sandbox.docs_deploy.subprocess.run")
@patch("sandbox.docs_deploy.resolve_docs_builder", return_value="/usr/local/bin/zensical")
def test_build_docs_site_writes_deploy_info_and_handles_failure(mock_builder, mock_run, tmp_path):
    repo_dir = tmp_path / "repo"
    repo_dir.mkdir()
    (repo_dir / "mkdocs.yml").write_text("site_name: Test\n", encoding="utf-8")

    def fake_build(cmd, **_kwargs):
        (repo_dir / "site").mkdir(exist_ok=True)
        (repo_dir / "site" / "index.html").write_text("<h1>Docs</h1>", encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0, "Built cleanly\n", "")

    mock_run.side_effect = fake_build
    logs: list[str] = []
    site_dir = build_docs_site(repo_dir, commit="deadbeefcafe", commit_short="deadbee", log_cb=logs.append)
    assert site_dir == repo_dir / "site"
    info = json.loads((site_dir / "deploy-info.json").read_text(encoding="utf-8"))
    assert info["commit"] == "deadbeefcafe"
    assert "Built cleanly" in logs

    mock_run.side_effect = None
    mock_run.return_value = subprocess.CompletedProcess([], 1, "", "Broken link")
    with pytest.raises(RuntimeError, match="Documentation build failed"):
        build_docs_site(repo_dir, commit="deadbeefcafe", commit_short="deadbee")


@patch("sandbox.docs_deploy.subprocess.run")
@patch("sandbox.docs_deploy.resolve_wrangler_command", return_value=["wrangler"])
def test_legacy_publish_docs_to_cloudflare_invokes_wrangler(mock_wrangler, mock_run, tmp_path):
    site_dir = tmp_path / "site"
    site_dir.mkdir()
    mock_run.return_value = subprocess.CompletedProcess([], 0, "Success!\n", "")
    publish_docs_to_cloudflare(
        site_dir, project_name="modal-sandboxes-docs", branch="main",
        account_id="acct-123", api_token="cf-secret-tok", repo_dir=tmp_path,
    )
    args = mock_run.call_args.args[0]
    assert args[:4] == ["wrangler", "pages", "deploy", str(site_dir)]
    assert mock_run.call_args.kwargs["env"]["CLOUDFLARE_API_TOKEN"] == "cf-secret-tok"


def test_execute_docs_publish_checks_out_builds_publishes_and_verifies(tmp_path):
    seen: dict = {}

    def checkout(destination, commit, values):
        seen["checkout"] = (destination, commit, values)
        destination.mkdir(parents=True)
        return destination

    def build(repo_dir, *, commit, commit_short, log_cb=None):
        site = repo_dir / "site"
        site.mkdir()
        write_deploy_info_json(site, commit=commit, commit_short=commit_short)
        return site

    def publish(site_dir, **kwargs):
        seen["publish"] = (site_dir, kwargs)
        return {"id": "dpl_1", "url": "https://docs-abc.vercel.app", "state": "BUILDING"}

    def verify(deployment_id, target_url, commit):
        seen["verify"] = (deployment_id, target_url, commit)

    result = execute_docs_publish(
        COMMIT,
        factory_root=tmp_path,
        env={
            "FACTORY_DOCS_VERCEL_PROJECT_ID": "prj_docs",
            "APPS_BASE_DOMAIN": "apps.example.com",
            "GH_ORG_NAME": "example",
        },
        checkout_fn=checkout,
        build_fn=build,
        publish_fn=publish,
        verify_fn=verify,
        credentials=object(),
    )

    assert result == {
        "commit": COMMIT, "project_id": "prj_docs", "target_url": "https://docs.apps.example.com",
        "deployment_id": "dpl_1", "url": "https://docs-abc.vercel.app", "verified": True,
    }
    assert seen["checkout"][1] == COMMIT
    assert seen["publish"][0].name == "site"
    assert seen["publish"][1]["project_id"] == "prj_docs"
    assert seen["publish"][1]["commit"] == COMMIT
    assert seen["publish"][1]["target_url"] == "https://docs.apps.example.com"
    assert seen["verify"] == ("dpl_1", "https://docs.apps.example.com", COMMIT)


def test_execute_docs_publish_requires_the_project_id_and_a_full_commit(tmp_path):
    with pytest.raises(ValueError, match="FACTORY_DOCS_VERCEL_PROJECT_ID"):
        execute_docs_publish(
            COMMIT, factory_root=tmp_path, env={"APPS_BASE_DOMAIN": "apps.example.com"},
            checkout_fn=lambda *_a: pytest.fail("no checkout"),
        )
    with pytest.raises(ValueError, match="full Git commit"):
        execute_docs_publish("main", factory_root=tmp_path, env={"FACTORY_DOCS_VERCEL_PROJECT_ID": "p"})


def test_cli_main_runs_the_host_operation_and_prints_logs(monkeypatch, capsys):
    seen = {}

    def run(operation, payload, *, local_fn=None):
        seen.update(operation=operation, payload=payload)
        return {"commit": COMMIT, "verified": True, "logs": ["Building documentation..."]}

    monkeypatch.setattr(host_operations, "run_host_operation", run)
    assert docs_deploy.main(["--commit", COMMIT]) == 0
    out = capsys.readouterr().out
    assert "Building documentation..." in out
    assert '"verified": true' in out
    assert seen == {"operation": "docs", "payload": {"commit": COMMIT}}


def test_local_docs_operation_returns_collected_logs(monkeypatch):
    monkeypatch.setattr(
        docs_deploy, "execute_docs_publish",
        lambda commit, *, log_cb=None: (log_cb("Built") if log_cb else None) or {"commit": commit},
    )
    assert docs_deploy._execute_local({"commit": COMMIT}) == {"commit": COMMIT, "logs": ["Built"]}


def test_execute_docs_publish_reads_project_id_from_the_container_root_env(tmp_path, monkeypatch):
    """The stack .env is mounted at /app/.env; the operation reads the project ID from factory_root/.env."""
    for name in ("APPS_BASE_DOMAIN", "GH_ORG_NAME", "GH_TOKEN", "GITHUB_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("FACTORY_DOCS_VERCEL_PROJECT_ID", "prj_stale_container")
    (tmp_path / ".env").write_text(
        "FACTORY_DOCS_VERCEL_PROJECT_ID=prj_env\nAPPS_BASE_DOMAIN=apps.example.com\n", encoding="utf-8",
    )

    def checkout(destination, commit, values):
        destination.mkdir(parents=True)
        return destination

    result = execute_docs_publish(
        COMMIT, factory_root=tmp_path,
        checkout_fn=checkout,
        build_fn=lambda repo_dir, *, commit, commit_short, log_cb=None: (
            (repo_dir / "site").mkdir() or repo_dir / "site"
        ),
        publish_fn=lambda site_dir, **kwargs: {"id": "dpl_env"},
        verify_fn=lambda deployment_id, target_url, commit: None,
    )
    assert result["project_id"] == "prj_env"
    assert result["verified"] is True


def test_remote_docs_operation_uses_installed_host_service_module(monkeypatch):
    calls = []

    def runner(command, **kwargs):
        calls.append((command, kwargs))
        return SimpleNamespace(
            returncode=0, stderr=b"",
            stdout=json.dumps({"ok": True, "result": {"commit": COMMIT, "verified": True}}).encode(),
        )

    monkeypatch.setattr(host_operations, "_local_mode", lambda *_a, **_kw: False)
    monkeypatch.setattr(host_operations, "_runtime_env", lambda: {})
    monkeypatch.setattr(host_operations, "_build_ssh", lambda config, script: ["ssh", "host", script])

    result = host_operations.run_host_operation(
        "docs", {"commit": COMMIT}, config=SimpleNamespace(host="host"), runner=runner,
    )

    assert result == {"commit": COMMIT, "verified": True}
    command, kwargs = calls[0]
    script = command[-1]
    assert "docker exec" not in script and "docker compose" not in script
    assert "/opt/factory-backend/live/current/.venv/bin/python" in script
    assert "--module sandbox.host_operations -- serve docs" in script
    assert json.loads(kwargs["input"]) == {"operation": "docs", "payload": {"commit": COMMIT}}


def test_infra_docs_routes_through_run_infra_cli(monkeypatch):
    from sandbox.main import run_infra_cli

    seen = {}

    def run(operation, payload, *, local_fn=None):
        seen.update(operation=operation, payload=payload)
        return {"commit": COMMIT, "verified": True, "logs": ["Built docs"]}

    monkeypatch.setattr(host_operations, "run_host_operation", run)
    assert run_infra_cli(["docs", "--commit", COMMIT]) == 0
    assert seen == {"operation": "docs", "payload": {"commit": COMMIT}}
