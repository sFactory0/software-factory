"""The Preview Factory's Vercel release service, its host API routes, the job's HTTP client, and web retirement (ADR 0212).

Every test uses fakes. Nothing reaches the network, Vercel, Docker, or a Factory Host.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from sandbox import preview_release
from sandbox.preview_release import HostPreviewPlatform, PreviewRelease
from sandbox.vercel import _preview_release as backend_release
from sandbox.vercel._alias import AliasResult
from sandbox.vercel._client import VercelApiError
from sandbox.vercel._preview_release import PROJECT_KEY, PreviewReleaseService
from sandbox.vercel._routes import create_router
from sandbox.vercel._service import VercelError

COMMIT = "e" * 40
PROJECT = "prj_factory_dashboard"


# --- Backend release service: role and commit writes precede the upload ------------------------------------


class FakeApi:
    def __init__(self, events, *, role_error=None):
        self.events = events
        self.role_error = role_error

    def set_instance_role(self, project_id, environment):
        self.events.append(("role", project_id, environment))
        if self.role_error is not None:
            raise self.role_error
        return {}

    def set_project_env(self, project_id, key, value, *, target="production"):
        self.events.append(("env", key, value, target))
        return {}

    def deployment(self, deployment_id):
        self.events.append(("deployment", deployment_id))
        return {"readyState": "READY"}


class FakeCredentials:
    def connection(self):
        return {"team_id": "team_abc"}

    def access_token(self):
        return "tok"


def _service(events, *, role_error=None, monkeypatch=None):
    api = FakeApi(events, role_error=role_error)
    return PreviewReleaseService(
        FakeCredentials(),
        env={PROJECT_KEY: PROJECT, "APPS_BASE_DOMAIN": "apps.example.com"},
        repository_root=Path("/unused"),
        api_factory=lambda token, team_id=None: api,
    )




def test_the_preview_role_and_commit_are_written_before_the_upload(monkeypatch):
    events: list = []

    class FakeSource:
        def __init__(self, root, token, *, scope=None, exporter=None, **_kw):
            events.append(("upload-init", scope))

        def deploy(self, commit, project_id, *, deployment_environment="production"):
            events.append(("upload", commit[:7], project_id, deployment_environment))
            return SimpleNamespace(id="dpl_9", url="factory-dashboard-9.vercel.app", state="BUILDING")

    monkeypatch.setattr(backend_release, "VercelCliSource", FakeSource)
    monkeypatch.setattr(backend_release, "_source_exporter", lambda root, env: (lambda c, d: None))
    result = _service(events).release(COMMIT)

    assert [event[0] for event in events] == ["role", "env", "upload-init", "upload"]
    assert events[0] == ("role", PROJECT, "preview")
    assert events[1] == ("env", "NEXT_PUBLIC_DASHBOARD_COMMIT", COMMIT, "preview")
    assert events[3] == ("upload", COMMIT[:7], PROJECT, "preview")
    assert result == {"deployment_id": "dpl_9", "url": "factory-dashboard-9.vercel.app", "state": "BUILDING"}


def test_a_refused_role_write_creates_no_deployment(monkeypatch):
    events: list = []
    uploads: list = []

    class FakeSource:
        def __init__(self, *_a, **_kw):
            pass

        def deploy(self, *_a, **_kw):
            uploads.append("upload")
            raise AssertionError("no deployment may be created after a refused role write")

    monkeypatch.setattr(backend_release, "VercelCliSource", FakeSource)
    monkeypatch.setattr(backend_release, "_source_exporter", lambda root, env: (lambda c, d: None))
    service = _service(events, role_error=VercelApiError("Vercel refused the request", status=403))
    with pytest.raises(VercelError, match="no deployment was created") as refused:
        service.release(COMMIT)
    assert refused.value.status == 403
    assert uploads == []


def test_a_release_needs_a_full_commit_and_a_connection(monkeypatch):
    service = _service([])
    with pytest.raises(VercelError, match="40-character commit"):
        service.release("main")

    class Disconnected(FakeCredentials):
        def connection(self):
            return None

    disconnected = PreviewReleaseService(Disconnected(), env={PROJECT_KEY: PROJECT})
    with pytest.raises(VercelError, match="not connected") as missing:
        disconnected.release(COMMIT)
    assert missing.value.status == 401


def test_the_backend_alias_reports_the_alias_record(monkeypatch):
    seen: dict = {}

    def fake_alias(deployment, domain, token, *, scope=None, **_kw):
        seen.update(deployment=deployment, domain=domain, token=token, scope=scope)
        return AliasResult(alias="preview.apps.example.com", deployment=deployment, state="aliased")

    monkeypatch.setattr(backend_release, "set_preview_alias", fake_alias)
    record = _service([]).alias("https://factory-dashboard-9.vercel.app")
    assert record == {"alias": "preview.apps.example.com", "deployment": "https://factory-dashboard-9.vercel.app",
                      "state": "aliased", "detail": None}
    assert seen == {"deployment": "https://factory-dashboard-9.vercel.app", "domain": "apps.example.com",
                    "token": "tok", "scope": "team_abc"}


def test_the_backend_reads_one_deployment_state_without_writing():
    events: list = []
    state = _service(events).deployment_state("dpl_9")
    assert state == {"deployment_id": "dpl_9", "state": "READY"}
    assert events == [("deployment", "dpl_9")]


# --- Routes: the host API exposes the three Preview steps behind Basic auth ---------------------------------


class FakePreviews:
    def __init__(self):
        self.calls: list = []

    def release(self, commit):
        self.calls.append(("release", commit))
        return {"deployment_id": "dpl_9", "url": "factory-dashboard-9.vercel.app", "state": "BUILDING"}

    def deployment_state(self, deployment_id):
        self.calls.append(("state", deployment_id))
        return {"deployment_id": deployment_id, "state": "READY"}

    def alias(self, url):
        self.calls.append(("alias", url))
        return {"alias": "preview.apps.example.com", "deployment": url, "state": "aliased", "detail": None}


def _client(previews):
    app = FastAPI()
    app.include_router(create_router(lambda: None, None, previews=previews))
    return TestClient(app)


def test_the_preview_routes_run_the_three_steps_and_refuse_a_missing_commit():
    previews = FakePreviews()
    client = _client(previews)

    released = client.post("/api/vercel/preview/release", json={"commit": COMMIT})
    assert released.status_code == 200 and released.json()["deployment_id"] == "dpl_9"
    assert client.get("/api/vercel/preview/deployments/dpl_9").json()["state"] == "READY"
    aliased = client.post("/api/vercel/preview/alias", json={"url": "factory-dashboard-9.vercel.app"})
    assert aliased.json()["state"] == "aliased"
    assert client.post("/api/vercel/preview/release", json={}).status_code == 422
    assert previews.calls == [
        ("release", COMMIT), ("state", "dpl_9"), ("alias", "factory-dashboard-9.vercel.app"),
    ]


def test_the_preview_routes_are_unavailable_without_a_service():
    assert _client(None).post("/api/vercel/preview/release", json={"commit": COMMIT}).status_code == 503


# --- The job's HTTP platform: the three steps reach the Factory Backend with the host API pair -------------


def test_the_host_platform_posts_each_step_with_the_shared_pair_and_reports_failures(monkeypatch):
    sent: list = []

    class Response:
        def __init__(self, status, body):
            self.status_code = status
            self._body = body
            self.text = str(body)

        def json(self):
            return self._body

    replies = iter([
        Response(200, {"deployment_id": "dpl_9", "url": "factory-dashboard-9.vercel.app", "state": "BUILDING"}),
        Response(200, {"deployment_id": "dpl_9", "state": "READY"}),
        Response(200, {"alias": "preview.apps.example.com", "deployment": "x", "state": "aliased", "detail": None}),
        Response(503, {"detail": "Vercel sign-in expired."}),
    ])

    def request(method, url, **kwargs):
        sent.append((method, url, kwargs["auth"], kwargs.get("json")))
        return next(replies)

    values = {"WEB_UI_USERNAME": "operator", "WEB_UI_PASSWORD": "secret-pair", "APPS_BASE_DOMAIN": "apps.example.com"}
    platform = HostPreviewPlatform(values, "apps.example.com", request=request)
    assert platform.origin == "https://api.apps.example.com"

    release = platform.release(COMMIT)
    assert release == PreviewRelease(deployment_id="dpl_9", url="factory-dashboard-9.vercel.app", state="BUILDING")
    assert platform.deployment_state("dpl_9") == "READY"
    assert platform.alias("factory-dashboard-9.vercel.app").state == "aliased"
    with pytest.raises(RuntimeError, match=r"HTTP 503\): Vercel sign-in expired"):
        platform.deployment_state("dpl_9")

    assert sent[0] == ("POST", "https://api.apps.example.com/api/vercel/preview/release",
                       ("operator", "secret-pair"), {"commit": COMMIT})
    assert sent[1][1] == "https://api.apps.example.com/api/vercel/preview/deployments/dpl_9"
    assert sent[2][3] == {"url": "factory-dashboard-9.vercel.app"}


def test_an_unreadable_alias_reply_is_treated_as_uncertain():
    class Response:
        status_code = 200
        text = "{}"

        def json(self):
            return {}

    platform = HostPreviewPlatform(
        {"WEB_UI_USERNAME": "u", "WEB_UI_PASSWORD": "p", "APPS_BASE_DOMAIN": "apps.example.com"},
        "apps.example.com", request=lambda *_a, **_k: Response(),
    )
    assert platform.alias("factory-dashboard-9.vercel.app").state == "uncertain"


# --- Web retirement: one targeted remove, then a check that it is gone -------------------------------------


def test_the_retirement_removes_only_the_preview_web_container(monkeypatch):
    commands: list = []

    def fake_run(cmd, **_kwargs):
        commands.append(" ".join(cmd))
        return SimpleNamespace(returncode=0, stdout="PREVIEW_WEB_RETIRED\n", stderr="")

    monkeypatch.setattr(preview_release.subprocess, "run", fake_run)
    cfg = SimpleNamespace(host="203.0.113.10", user="root", port=22, key_path=Path("/tmp/k"))
    preview_release.retire_preview_web(cfg)
    assert len(commands) == 1
    assert "docker rm -f factory-staging-web" in commands[0]
    assert "factory-staging-backend" not in commands[0]


def test_a_retirement_that_leaves_the_container_is_an_error(monkeypatch):
    monkeypatch.setattr(
        preview_release.subprocess, "run",
        lambda *_a, **_k: SimpleNamespace(returncode=1, stdout="WEB_STILL_PRESENT\n", stderr=""),
    )
    cfg = SimpleNamespace(host="203.0.113.10", user="root", port=22, key_path=Path("/tmp/k"))
    with pytest.raises(RuntimeError, match="Could not retire factory-staging-web"):
        preview_release.retire_preview_web(cfg)
