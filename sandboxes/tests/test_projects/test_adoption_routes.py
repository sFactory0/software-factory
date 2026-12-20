"""Route tests for interactive `/api/projects/*` connect, detect, confirm, provision, and launch endpoints."""

from __future__ import annotations

import hashlib
from pathlib import Path

from fastapi.testclient import TestClient

from sandbox import web as sandbox_web
from sandbox.apps import _routes as apps_routes
from sandbox.apps._models import FactoryAppRecord, LaunchRequestRecord
from sandbox.config_store import StoredFile
from sandbox.projects import _routes as project_routes
from sandbox.projects._github import RemoteProjectRevision
from sandbox.projects._manifest import ProjectManifestStore
from sandbox.projects._provision import ProvisionReport, ResourceOutcome
from sandbox.staging_env import MergeResult


class MemoryConfig:
    """In-memory Central Config Store stub supporting project manifests."""

    def __init__(self) -> None:
        self.files: dict[str, tuple[str, bytes]] = {}
        self.seq = 0

    def read(self, path: str) -> StoredFile | None:
        item = self.files.get(path)
        return StoredFile(path=path, sha=item[0], content=item[1]) if item else None

    def write(
        self,
        path: str,
        content: bytes,
        message: str,
        *,
        expected_sha: str | None = None,
    ) -> StoredFile:
        del message, expected_sha
        self.seq += 1
        sha = f"s-{self.seq}"
        self.files[path] = (sha, content)
        return StoredFile(path=path, sha=sha, content=content)

    def list_directory(self, path: str) -> list[dict[str, str]]:
        prefix = path.rstrip("/") + "/"
        seen: set[str] = set()
        out: list[dict[str, str]] = []
        for full in sorted(self.files):
            if not full.startswith(prefix):
                continue
            rest = full[len(prefix) :]
            name = rest.split("/", 1)[0]
            if name in seen:
                continue
            seen.add(name)
            out.append({"name": name, "type": "dir" if "/" in rest else "file"})
        return out


class FakeCoordinator:
    """Minimal LaunchCoordinator stub capturing Step-4 `$adopt-project` app dispatches."""

    def __init__(self) -> None:
        self.created: list = []
        self.dispatched: list[str] = []
        self.apps: list[FactoryAppRecord] = []

    def list_apps_with_status(self) -> list[FactoryAppRecord]:
        return list(self.apps)

    def create_and_dispatch(self, payload, *, dispatch_fn):
        self.created.append(payload)
        app = FactoryAppRecord(
            app_id="app-connect-1",
            slug=payload.name or "connect-example-service",
            title="connect-example-service",
            prompt=payload.prompt,
            repo=payload.repo,
            branch=payload.branch,
            worktree_branch=None,
            workspace_path="/workspace/example-service",
            template="nextjs",
            web_app=payload.web_app,
            grill_with_docs=payload.grill_with_docs,
            mobile_app=payload.mobile_app,
            vm=payload.vm,
            testing=payload.testing,
            t3=True,
            modal=payload.modal,
            sops=payload.sops,
            no_cloudflare=payload.no_cloudflare,
            adoption_sha256=payload.adoption_sha256,
            status="provisioning",
            created_at="2026-12-06T00:00:00Z",
            updated_at="2026-12-06T00:00:00Z",
        )
        launch = LaunchRequestRecord(request_id="req-step4-1", app_id="app-connect-1", status="queued")
        self.apps = [app]
        dispatch_fn("req-step4-1")
        return app, launch


def _setup(monkeypatch):
    cfg = MemoryConfig()
    manifests = ProjectManifestStore(cfg)
    coordinator = FakeCoordinator()

    monkeypatch.setenv("WEB_UI_USERNAME", "admin")
    monkeypatch.setenv("WEB_UI_PASSWORD", "test-pass")
    monkeypatch.setattr(project_routes, "_store", lambda: manifests)
    monkeypatch.setattr(
        project_routes,
        "_contexts",
        lambda: ("example-org", "gh-secret", manifests),
    )
    monkeypatch.setattr(
        project_routes,
        "probe_provision_readiness",
        lambda: {"ready": True, "missing": []},
    )
    monkeypatch.setattr(apps_routes, "get_coordinator", lambda: coordinator)
    monkeypatch.setattr(
        apps_routes,
        "_dispatch_launch",
        lambda req_id, coord: coordinator.dispatched.append(req_id),
    )
    return TestClient(sandbox_web.app), cfg, manifests, coordinator


def test_connect_detail_and_wrong_org_validation(monkeypatch) -> None:
    client, _, manifests, _ = _setup(monkeypatch)
    monkeypatch.setattr(
        project_routes,
        "_detect_revision",
        lambda owner, repo, token: RemoteProjectRevision(default_branch="main", commit_sha="a" * 40),
    )

    bad_org = client.post(
        "/api/projects/connect",
        auth=("admin", "test-pass"),
        json={"repo": "other-org/example-service"},
    )
    assert bad_org.status_code == 400

    connected = client.post(
        "/api/projects/connect",
        auth=("admin", "test-pass"),
        json={"repo": "example-org/example-service"},
    )
    assert connected.status_code == 200
    assert connected.json() == {"repo": "example-service", "features": []}
    assert manifests.connected_repos() == ["example-service"]

    detail = client.get("/api/projects/example-service/detail", auth=("admin", "test-pass"))
    assert detail.status_code == 200
    payload = detail.json()
    assert payload["repo"] == "example-service"
    assert any(item["id"] == "auth" and "database" in item["requires"] for item in payload["feature_catalog"])
    assert payload["provision_readiness"] == {"ready": True, "missing": []}
    assert "decisions" not in payload


def test_decision_routes_are_removed(monkeypatch) -> None:
    client, _, _, _ = _setup(monkeypatch)
    assert client.get("/api/decisions", auth=("admin", "test-pass")).status_code == 404
    assert client.post("/api/decisions", auth=("admin", "test-pass"), json={}).status_code == 404


def test_detect_preview_confirm_provision_and_launch_integration(monkeypatch, tmp_path: Path) -> None:
    client, _, manifests, coordinator = _setup(monkeypatch)
    manifests.register("example-service")

    commit = "b" * 40
    monkeypatch.setattr(
        project_routes,
        "_detect_revision",
        lambda owner, repo, token: RemoteProjectRevision(default_branch="main", commit_sha=commit),
    )

    def _fake_fetch(owner: str, repo: str, token: str, commit_sha: str, dest: Path) -> Path:
        del owner, repo, token, commit_sha
        dest.mkdir(parents=True, exist_ok=True)
        (dest / "package.json").write_text('{"dependencies":{"pg":"^8.11.0","mongoose":"^8.0.0"}}', encoding="utf-8")
        (dest / "src").mkdir()
        (dest / "src" / "db.ts").write_text("import { Pool } from 'pg';\n", encoding="utf-8")
        (dest / "src" / "mongo.ts").write_text("import mongoose from 'mongoose';\n", encoding="utf-8")
        return dest

    monkeypatch.setattr(project_routes, "_fetch_checkout", _fake_fetch)

    detect_resp = client.post("/api/projects/example-service/detect", auth=("admin", "test-pass"))
    assert detect_resp.status_code == 200
    det = detect_resp.json()
    assert det["default_branch"] == "main"
    assert det["commit"] == commit
    db_svc = next(s for s in det["services"] if s["feature"] == "database")
    assert db_svc["libraries"] == ["pg"]
    assert db_svc["files"] == ["src/db.ts"]
    assert any(item["library"] == "mongoose" for item in det["unrecognized_libraries"])

    # Auth is open by default; an allowlist closes it.
    no_email = client.post(
        "/api/projects/example-service/adoption/preview",
        auth=("admin", "test-pass"),
        json={"features": ["auth"], "signup_emails": []},
    )
    assert no_email.status_code == 200
    assert no_email.json()["signup_open"] is True
    assert "Sign-up is open to any email" in no_email.json()["exact_text"]

    preview_resp = client.post(
        "/api/projects/example-service/adoption/preview",
        auth=("admin", "test-pass"),
        json={
            "features": ["auth"],
            "signup_emails": ["operator@example.com"],
            "detection": det,
        },
    )
    assert preview_resp.status_code == 200
    pv = preview_resp.json()
    assert pv["all_features"] == ["web", "database", "auth"]
    assert pv["signup_open"] is False
    assert pv["sha256"] == hashlib.sha256(pv["exact_text"].encode("utf-8")).hexdigest()
    assert "Auth sign-up (operator@example.com)" in pv["exact_text"]

    calls: list[tuple] = []
    monkeypatch.setattr(
        project_routes,
        "_run_provision",
        lambda repo, feats, **kwargs: calls.append((repo, list(feats))) or ProvisionReport(
            repo=repo,
            resource_plane_project=repo,
            resources=(
                ResourceOutcome(feature="database", kind="postgres", name=f"{repo}-db", created=True),
                ResourceOutcome(
                    feature="auth",
                    kind="auth",
                    name="sign-up open by default",
                    created=False,
                ),
            ),
            merge=MergeResult(
                values={
                    "DATABASE_URL": "secret://val",
                    "SIGNUP_OPEN": "false",
                    "SIGNUP_ALLOWLIST": "operator@example.com",
                },
                added=("DATABASE_URL", "SIGNUP_OPEN", "SIGNUP_ALLOWLIST"),
                kept=(),
                replaced=(),
            ),
            wrote_staging_env=True,
        ),
    )

    confirmation = {
        "features": ["auth"],
        "signup_emails": pv["signup_emails"],
        "signup_open": pv["signup_open"],
        "detection": det,
    }

    # A changed confirmation digest refuses both provisioning and launch.
    bad_sha = "0" * 64
    refused = client.post(
        "/api/projects/example-service/provision",
        auth=("admin", "test-pass"),
        json={**confirmation, "expected_sha256": bad_sha},
    )
    assert refused.status_code == 409
    assert calls == []
    bad_launch = client.post(
        "/api/projects/example-service/launch-integration",
        auth=("admin", "test-pass"),
        json={**confirmation, "expected_sha256": bad_sha, "branch": "main"},
    )
    assert bad_launch.status_code == 409
    assert coordinator.created == []

    prov_resp = client.post(
        "/api/projects/example-service/provision",
        auth=("admin", "test-pass"),
        json={**confirmation, "expected_sha256": pv["sha256"]},
    )
    assert prov_resp.status_code == 200
    prov = prov_resp.json()
    assert prov["added_keys"] == ["DATABASE_URL", "SIGNUP_OPEN", "SIGNUP_ALLOWLIST"]
    assert prov["confirmed_features"] == ["web", "database", "auth"]
    assert "decision_id" not in prov
    assert "secret://val" not in prov_resp.text
    assert calls == [("example-service", ["database", "auth"])]

    launch_resp = client.post(
        "/api/projects/example-service/launch-integration",
        auth=("admin", "test-pass"),
        json={**confirmation, "expected_sha256": pv["sha256"], "branch": "main"},
    )
    assert launch_resp.status_code == 202, launch_resp.text
    assert launch_resp.json()["request_id"] == "req-step4-1"
    assert coordinator.dispatched == ["req-step4-1"]
    launched = coordinator.created[0]
    assert launched.repo == "example-org/example-service"
    assert launched.adoption_sha256 == pv["sha256"]
    assert launched.web_app is False
    assert launched.modal is False
    assert launched.sops is False
    assert "$adopt-project" in launched.prompt
    assert pv["sha256"] in launched.prompt
    assert "confirmed adoption sha256" in launched.prompt
