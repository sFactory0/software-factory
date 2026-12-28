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
from sandbox._dashboard_env import PREVIEW_DASHBOARD_ORIGIN
from sandbox.caddy_wildcard import render_dashboard_split_route
from sandbox.host_api import render_preview_api_route
from sandbox.preview_release import HostPreviewPlatform, PreviewRelease, preview_basic_auth
from sandbox.vercel import _preview_release as backend_release
from sandbox.vercel._alias import AliasResult
from sandbox.vercel._client import VercelApiError
from sandbox.vercel._preview_release import PROJECT_KEY, PreviewReleaseService
from sandbox.vercel._routes import create_router
from sandbox.vercel._service import VercelError

pytestmark = pytest.mark.slow_sandbox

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
    monkeypatch.setattr(backend_release, "release_exporter", lambda root, env, sources: (lambda c, d: None))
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
    monkeypatch.setattr(backend_release, "release_exporter", lambda root, env, sources: (lambda c, d: None))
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

    def fake_alias(deployment, token, *, scope=None, **_kw):
        seen.update(deployment=deployment, token=token, scope=scope)
        return AliasResult(alias="sf-factory-preview.vercel.app", deployment=deployment, state="aliased")

    monkeypatch.setattr(backend_release, "set_preview_alias", fake_alias)
    record = _service([]).alias("https://factory-dashboard-9.vercel.app")
    assert record == {"alias": "sf-factory-preview.vercel.app", "deployment": "https://factory-dashboard-9.vercel.app",
                      "state": "aliased", "detail": None}
    assert seen == {"deployment": "https://factory-dashboard-9.vercel.app",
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
        return {"alias": "sf-factory-preview.vercel.app", "deployment": url, "state": "aliased", "detail": None}


def _client(previews):
    app = FastAPI()
    app.include_router(create_router(lambda: None, previews=previews))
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


def test_the_host_platform_posts_each_step_with_the_staging_pair_and_reports_failures(monkeypatch):
    sent: list = []

    class Response:
        def __init__(self, status, body):
            self.status_code = status
            self._body = body
            self.text = str(body)

        def json(self):
            return self._body

    replies = iter([
        Response(200, {"commit": COMMIT, "bytes": len(ARCHIVE)}),
        Response(200, {"deployment_id": "dpl_9", "url": "factory-dashboard-9.vercel.app", "state": "BUILDING"}),
        Response(200, {"deployment_id": "dpl_9", "state": "READY"}),
        Response(200, {"alias": "sf-factory-preview.vercel.app", "deployment": "x", "state": "aliased", "detail": None}),
        Response(503, {"detail": "Vercel sign-in expired."}),
    ])

    def request(method, url, **kwargs):
        sent.append((method, url, kwargs["auth"], kwargs.get("json")))
        return next(replies)

    values = {"WEB_UI_USERNAME": "operator", "WEB_UI_PASSWORD": "shared-pair", "APPS_BASE_DOMAIN": "apps.example.com",
              "STAGING_WEB_UI_USERNAME": "factory-preview", "STAGING_WEB_UI_PASSWORD": "secret-pair"}
    platform = HostPreviewPlatform(values, "apps.example.com", request=request, archive=lambda _commit: ARCHIVE)
    assert platform.origin == "https://preview-api.apps.example.com"

    release = platform.release(COMMIT)
    assert release == PreviewRelease(deployment_id="dpl_9", url="factory-dashboard-9.vercel.app", state="BUILDING")
    assert platform.deployment_state("dpl_9") == "READY"
    assert platform.alias("factory-dashboard-9.vercel.app").state == "aliased"
    with pytest.raises(RuntimeError, match=r"HTTP 503\): Vercel sign-in expired"):
        platform.deployment_state("dpl_9")

    assert sent[0] == ("PUT", f"https://preview-api.apps.example.com/api/vercel/source/{COMMIT}",
                       ("factory-preview", "secret-pair"), None)
    assert sent[1] == ("POST", "https://preview-api.apps.example.com/api/vercel/preview/release",
                       ("factory-preview", "secret-pair"), {"commit": COMMIT})
    assert sent[2][1] == "https://preview-api.apps.example.com/api/vercel/preview/deployments/dpl_9"
    assert sent[3][3] == {"url": "factory-dashboard-9.vercel.app"}


def test_an_unreadable_alias_reply_is_treated_as_uncertain():
    class Response:
        status_code = 200
        text = "{}"

        def json(self):
            return {}

    platform = HostPreviewPlatform(
        {"STAGING_WEB_UI_USERNAME": "u", "STAGING_WEB_UI_PASSWORD": "p", "APPS_BASE_DOMAIN": "apps.example.com"},
        "apps.example.com", request=lambda *_a, **_k: Response(),
    )
    assert platform.alias("factory-dashboard-9.vercel.app").state == "uncertain"


# --- The Preview origin (#779): the Preview backend's own origin, never the Production host API -------------

PREVIEW_VALUES = {
    "STAGING_WEB_UI_USERNAME": "operator", "STAGING_WEB_UI_PASSWORD": "secret-pair", "APPS_BASE_DOMAIN": "apps.example.com",
}
ARCHIVE = b"source-archive-for-the-pinned-commit"


class _Reply:
    status_code = 200

    def __init__(self, body):
        self._body = body
        self.text = str(body)

    def json(self):
        return self._body


def _answering(sent: list[str]):
    """Answers each Preview step with a success reply and records the URL it was sent to."""

    def request(_method, url, **_kwargs):
        sent.append(url)
        if url.endswith("/api/vercel/preview/release"):
            return _Reply({"deployment_id": "dpl_9", "url": "factory-dashboard-9.vercel.app", "state": "BUILDING"})
        if "/api/vercel/preview/deployments/" in url:
            return _Reply({"state": "READY"})
        return _Reply({"alias": "sf-factory-preview.vercel.app", "deployment": "x", "state": "aliased"})

    return request


def test_without_an_explicit_origin_the_preview_steps_reach_the_preview_backend_not_production(monkeypatch):
    monkeypatch.delenv("FACTORY_HOST_API_ORIGIN", raising=False)
    sent: list[str] = []
    platform = HostPreviewPlatform(dict(PREVIEW_VALUES), "apps.example.com", request=_answering(sent),
                                   archive=lambda _commit: ARCHIVE)
    assert platform.origin == "https://preview-api.apps.example.com"

    platform.release(COMMIT)
    platform.deployment_state("dpl_9")
    platform.alias("factory-dashboard-9.vercel.app")

    assert len(sent) == 4
    assert all(url.startswith("https://preview-api.apps.example.com/api/vercel/") for url in sent)
    assert not any(url.startswith("https://api.apps.example.com") for url in sent)


def test_an_explicit_preview_origin_is_used_for_every_step():
    sent: list[str] = []
    values = {**PREVIEW_VALUES, "FACTORY_HOST_API_ORIGIN": "https://preview-api.apps.example.com"}
    platform = HostPreviewPlatform(values, "apps.example.com", request=_answering(sent),
                                   archive=lambda _commit: ARCHIVE)
    assert platform.origin == "https://preview-api.apps.example.com"

    platform.release(COMMIT)
    assert sent == [
        f"https://preview-api.apps.example.com/api/vercel/source/{COMMIT}",
        "https://preview-api.apps.example.com/api/vercel/preview/release",
    ]


@pytest.mark.parametrize(
    "entry",
    [
        {"FACTORY_HOST_API_ORIGIN": "https://api.apps.example.com"},
        {"HOST_API_ORIGIN": "api.apps.example.com"},
        {"FACTORY_HOST_API_ORIGIN": "https://api.apps.example.com:443"},
    ],
    ids=["factory-origin-name", "alias-origin-name", "explicit-default-port"],
)
def test_an_explicit_production_origin_is_refused_before_any_call(entry):
    sent: list[str] = []
    with pytest.raises(RuntimeError, match="Production host API origin"):
        HostPreviewPlatform({**PREVIEW_VALUES, **entry}, "apps.example.com", request=_answering(sent))
    assert sent == []


def test_an_undeterminable_preview_origin_raises_before_any_call(monkeypatch):
    monkeypatch.delenv("APPS_BASE_DOMAIN", raising=False)
    monkeypatch.delenv("FACTORY_HOST_API_ORIGIN", raising=False)
    sent: list[str] = []
    values = {"WEB_UI_USERNAME": "operator", "WEB_UI_PASSWORD": "secret-pair"}
    with pytest.raises(RuntimeError, match="Preview origin cannot be determined"):
        HostPreviewPlatform(values, "", request=_answering(sent))
    assert sent == []


@pytest.mark.parametrize("entry", [{}, {"FACTORY_HOST_API_ORIGIN": "https://preview-api.apps.example.com"}],
                         ids=["derived-origin", "explicit-origin"])
def test_the_release_state_and_alias_steps_all_use_one_origin(entry):
    sent: list[str] = []
    platform = HostPreviewPlatform({**PREVIEW_VALUES, **entry}, "apps.example.com", request=_answering(sent),
                                   archive=lambda _commit: ARCHIVE)

    platform.release(COMMIT)
    platform.deployment_state("dpl_9")
    platform.alias("factory-dashboard-9.vercel.app")

    assert len(sent) == 4
    assert {url.split("/api/", 1)[0] for url in sent} == {platform.origin}


def test_the_preview_backend_is_verified_at_preview_api_not_staging(monkeypatch):
    """#773: the backend the job confirms is the one preview-api serves, the same origin the Vercel Preview calls."""
    from sandbox import preview_release
    from sandbox.deployments import _usage_canary

    seen: list[str] = []

    class Healthy:
        def raise_for_status(self):
            return None

    monkeypatch.setattr(preview_release.httpx, "get", lambda url, **_kw: (seen.append(url), Healthy())[1])
    monkeypatch.setattr(_usage_canary, "verify_public_usage", lambda origin, auth, timeout: seen.append(origin))

    preview_release.verify_preview_backend("apps.example.com", "factory-preview", "preview-only", timeout=5)

    assert seen == ["https://preview-api.apps.example.com/health", "https://preview-api.apps.example.com"]


# --- Web retirement: one targeted remove, then a check that it is gone -------------------------------------


def _route_writer(monkeypatch, events: list, *, ok=True):
    """Records each staging route write instead of reaching the Factory Host's Caddy."""
    routes: list = []

    def fake_route(_cfg, slug, fqdn, upstream, **kwargs):
        events.append("route")
        routes.append({"slug": slug, "fqdn": fqdn, "upstream": upstream, **kwargs})
        return ok, "Configured" if ok else "Caddy reload failed"

    monkeypatch.setattr(preview_release, "ensure_app_caddy_route", fake_route)
    return routes


def test_the_retirement_removes_only_the_preview_web_container(monkeypatch):
    commands: list = []
    events: list = []
    routes = _route_writer(monkeypatch, events)

    def fake_run(cmd, **_kwargs):
        commands.append(" ".join(cmd))
        events.append("docker")
        return SimpleNamespace(returncode=0, stdout="PREVIEW_WEB_RETIRED\n", stderr="")

    monkeypatch.setattr(preview_release.subprocess, "run", fake_run)
    cfg = SimpleNamespace(host="203.0.113.10", user="root", port=22, key_path=Path("/tmp/k"))
    preview_release.retire_preview_web(cfg, "apps.example.com")
    assert len(commands) == 1
    assert "docker rm -f factory-staging-web" in commands[0]
    assert "factory-staging-backend" not in commands[0]
    # The browser redirect is in place before the container it used to reach is removed (issue #774).
    assert events == ["route", "docker"]
    assert routes[0]["fqdn"] == "staging.apps.example.com"
    assert routes[0]["upstream"] == "http://factory-staging-backend:8000"
    assert routes[0]["bootstrap_wildcard"] is False


def test_the_retirement_route_redirects_browser_pages_and_keeps_the_backend_paths(monkeypatch):
    events: list = []
    routes = _route_writer(monkeypatch, events)
    monkeypatch.setattr(
        preview_release.subprocess, "run",
        lambda *_a, **_k: SimpleNamespace(returncode=0, stdout="PREVIEW_WEB_RETIRED\n", stderr=""),
    )
    cfg = SimpleNamespace(host="203.0.113.10", user="root", port=22, key_path=Path("/tmp/k"))
    preview_release.retire_preview_web(cfg, "apps.example.com")

    content = routes[0]["route_content"]
    assert "path /api/* /launch /snapshot /health\n" in content
    assert "redir https://sf-factory-preview.vercel.app{uri} 302" in content
    assert "factory-staging-web" not in content


def test_the_retirement_writes_the_browser_redirect_and_the_preview_api_host_in_one_snippet(monkeypatch):
    routes = _route_writer(monkeypatch, [])
    monkeypatch.setattr(
        preview_release.subprocess, "run",
        lambda *_a, **_k: SimpleNamespace(returncode=0, stdout="PREVIEW_WEB_RETIRED\n", stderr=""),
    )
    cfg = SimpleNamespace(host="203.0.113.10", user="root", port=22, key_path=Path("/tmp/k"))
    preview_release.retire_preview_web(cfg, "apps.example.com")

    content = routes[0]["route_content"]
    redirect = render_dashboard_split_route(
        "staging.apps.example.com", "http://factory-staging-backend:8000", None,
        browser_redirect_origin=PREVIEW_DASHBOARD_ORIGIN,
    )
    # Both blocks are written, so the Preview API host stays served after the web container is gone (#765).
    assert content == redirect + "\n" + render_preview_api_route("apps.example.com")
    assert content[len(redirect) + 1:] == render_preview_api_route("apps.example.com")
    assert "host preview-api.apps.example.com" in content


def test_a_failed_route_switch_keeps_the_web_container(monkeypatch):
    events: list = []
    _route_writer(monkeypatch, events, ok=False)
    monkeypatch.setattr(
        preview_release.subprocess, "run",
        lambda *_a, **_k: SimpleNamespace(returncode=0, stdout="PREVIEW_WEB_RETIRED\n", stderr=""),
    )
    cfg = SimpleNamespace(host="203.0.113.10", user="root", port=22, key_path=Path("/tmp/k"))
    with pytest.raises(RuntimeError, match="Could not redirect browser pages on staging.apps.example.com"):
        preview_release.retire_preview_web(cfg, "apps.example.com")
    assert events == ["route"]


def test_a_retirement_that_leaves_the_container_is_an_error(monkeypatch):
    _route_writer(monkeypatch, [])
    monkeypatch.setattr(
        preview_release.subprocess, "run",
        lambda *_a, **_k: SimpleNamespace(returncode=1, stdout="WEB_STILL_PRESENT\n", stderr=""),
    )
    cfg = SimpleNamespace(host="203.0.113.10", user="root", port=22, key_path=Path("/tmp/k"))
    with pytest.raises(RuntimeError, match="Could not retire factory-staging-web"):
        preview_release.retire_preview_web(cfg, "apps.example.com")


def test_preview_basic_auth_uses_only_the_staging_pair_and_refuses_the_shared_fallback():
    shared = {"WEB_UI_USERNAME": "operator", "WEB_UI_PASSWORD": "shared-secret"}
    preview_only = {**shared, "STAGING_WEB_UI_USERNAME": "factory-preview", "STAGING_WEB_UI_PASSWORD": "preview-only"}
    assert preview_basic_auth(preview_only) == ("factory-preview", "preview-only")
    for missing in (shared, {**shared, "STAGING_WEB_UI_USERNAME": "factory-preview"}):
        with pytest.raises(RuntimeError, match="STAGING_WEB_UI_USERNAME and STAGING_WEB_UI_PASSWORD") as refusal:
            preview_basic_auth(missing)
        assert "shared-secret" not in str(refusal.value)
    sent: list[str] = []
    with pytest.raises(RuntimeError, match="STAGING_WEB_UI_USERNAME"):
        HostPreviewPlatform({**shared, "APPS_BASE_DOMAIN": "apps.example.com"}, "apps.example.com", request=_answering(sent))
    assert sent == []
    platform = HostPreviewPlatform(
        {**preview_only, "APPS_BASE_DOMAIN": "apps.example.com"}, "apps.example.com", request=_answering(sent),
    )
    assert platform.auth == ("factory-preview", "preview-only")
