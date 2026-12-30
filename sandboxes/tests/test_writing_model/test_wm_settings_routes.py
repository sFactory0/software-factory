"""Factory Settings API, launch-time resolution, and applying the Writing Model to sandboxes."""

import base64
import json
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
import pytest

from sandbox.apps import CachedGitHubRepo, RepositoryCatalogCache
from sandbox.apps._store import FactoryStateStore, set_default_store
from sandbox.sign_ins import SignIns
from sandbox.web import app
from sandbox import writing_model
from sandbox.writing_model import _apply

pytestmark = pytest.mark.slow_sandbox


SIGN_IN_FILES = {
    "codex": {"auth.json": b'{"tokens":{"access_token":"synthetic-codex"}}'},
    "claude": {
        ".credentials.json": b'{"claudeAiOauth":{"accessToken":"synthetic-claude"}}',
        ".claude.json": b'{"oauthAccount":{"emailAddress":"synthetic"}}',
    },
    "opencode": {"key": b"sk-go-secret"},
}


@pytest.fixture
def client(tmp_path, monkeypatch):
    store = FactoryStateStore(root_dir=tmp_path)
    store.save_repo_catalog(RepositoryCatalogCache(org="owner", repos=[
        CachedGitHubRepo(full_name=f"owner/{n}", owner="owner", name=n) for n in ("software-factory", "app")]))
    set_default_store(store)
    monkeypatch.delenv("FACTORY_BACKEND_LOCAL", raising=False)
    monkeypatch.setenv("GH_ORG_NAME", "owner")
    for key in ("CODEX_PROFILE_VOLUME_PREFIX", "CLAUDE_PROFILE_VOLUME_PREFIX", "OPENCODE_GO_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "password")
    token = base64.b64encode(b"operator:password").decode()
    with TestClient(app, headers={"Authorization": f"Basic {token}"}) as c:
        c.store = store
        yield c
    set_default_store(None)


def test_requires_basic_auth(client):
    with TestClient(app) as anonymous:
        assert anonymous.get("/api/settings").status_code == 401
        assert anonymous.put("/api/settings", json={"writing_model": "codex-luna"}).status_code == 401
        assert anonymous.post("/api/settings/apply").status_code == 401
        assert anonymous.post("/api/agent-config/apply").status_code == 401


def test_generic_apply_route_uses_saved_effective_spec(client):
    from sandbox.agent_config import _apply as agent_apply

    with patch.object(agent_apply, "apply_to_running", return_value=[]) as run:
        response = client.post("/api/agent-config/apply")
    assert response.status_code == 200
    assert response.json() == {"results": []}
    run.assert_called_once_with(client.store.get_agent_config()[0])


def test_defaults_seed_the_repository_and_offer_only_configured_providers(client):
    view = client.get("/api/settings").json()
    assert view["writing_model"] == "antigravity-helium"
    assert view["writing_effort"] == "low"
    assert "subagent_model" not in view and "subagent_options" not in view
    assert view["default_repository"] == "owner/software-factory"
    assert view["updated_at"] is None and view["org"] == "owner"
    assert [o["id"] for o in view["options"]] == ["antigravity-helium"]
    assert view["options"][0]["thought_levels"] == [
        {"id": "low", "label": "Low"},
        {"id": "medium", "label": "Medium"},
        {"id": "high", "label": "High"},
        {"id": "xhigh", "label": "Extra High"},
    ]
    assert view["options"][0]["default_thought_level"] == "xhigh"


def test_settings_org_comes_from_the_live_github_organization_not_the_cached_catalog(client, monkeypatch):
    with patch("sandbox.env_store.resolve_gh_org", return_value=None):
        stale = client.get("/api/settings").json()
    assert stale["org"] is None
    assert stale["default_repository"] is None
    with patch("sandbox.env_store.resolve_gh_org", return_value="connected-org"):
        connected = client.get("/api/settings").json()
    assert connected["org"] == "connected-org"
    assert connected["default_repository"] == "connected-org/software-factory"


def test_gating_and_issue_readiness_come_from_the_eligible_sign_ins(client):
    signs = SignIns(client.store.database)
    for provider, name in (("codex", "Codex"), ("claude", "Claude"), ("opencode", "OpenCode")):
        card = signs.create_account(provider, name)
        signs.set_credentials(card["sign_ins"][0]["id"], SIGN_IN_FILES[provider], identity=f"{provider}@example.test")

    options = {o["id"]: o for o in client.get("/api/settings").json()["options"]}
    assert set(options) == {
        "antigravity-helium", "codex-luna", "claude-haiku", "opencode-go-deepseek", "opencode-go-hy4-flash",
    }
    assert options["codex-luna"]["provider"] == "codex" and options["claude-haiku"]["provider"] == "claudeAgent"
    assert options["codex-luna"]["provider_ready"] is True and options["codex-luna"]["provider_detail"] == "Codex sign-in is ready"
    assert options["opencode-go-deepseek"]["provider_ready"] is True
    assert options["opencode-go-deepseek"]["provider_detail"] == "OpenCode sign-in is ready"
    assert [l["id"] for l in options["opencode-go-deepseek"]["thought_levels"]] == ["low", "high", "max"]
    assert options["opencode-go-deepseek"]["default_thought_level"] == "high"
    hy4 = options["opencode-go-hy4-flash"]
    assert hy4["provider"] == "opencode"
    assert hy4["provider_ready"] is True and hy4["provider_detail"] == "OpenCode sign-in is ready"
    assert [l["id"] for l in hy4["thought_levels"]] == ["none", "high"]
    assert hy4["default_thought_level"] == "none"

    # A Codex Sign-in that needs signing in again stops offering Codex, unless it is the saved choice.
    codex_sign_in = signs.accounts("codex")[0]["sign_ins"][0]["id"]
    signs.mark_sign_in_required(codex_sign_in)
    assert "codex-luna" not in {o["id"] for o in client.get("/api/settings").json()["options"]}
    client.store.save_factory_settings("codex-luna", None)
    codex = {o["id"]: o for o in client.get("/api/settings").json()["options"]}["codex-luna"]
    assert codex["provider_ready"] is False
    assert codex["provider_detail"] == "No Codex sign-in is ready; sign in again under Settings → Providers"

    # The OpenCode Go entries are hidden without an eligible OpenCode Sign-in unless one is the saved choice.
    opencode_sign_in = signs.accounts("opencode")[0]["sign_ins"][0]["id"]
    signs.mark_sign_in_required(opencode_sign_in)
    available = {o["id"] for o in client.get("/api/settings").json()["options"]}
    assert "opencode-go-deepseek" not in available and "opencode-go-hy4-flash" not in available
    client.store.save_factory_settings("opencode-go-hy4-flash", None, writing_effort="none")
    saved_hy4 = {o["id"]: o for o in client.get("/api/settings").json()["options"]}["opencode-go-hy4-flash"]
    assert saved_hy4["provider_ready"] is False
    assert saved_hy4["provider_detail"] == "No OpenCode sign-in is ready; sign in again under Settings → Providers"


def test_save_validates_persists_and_allows_clearing_the_default_repository(client):
    assert client.put("/api/settings", json={"writing_model": "nope"}).status_code == 400
    assert client.put("/api/settings", json={"writing_model": "opencode-go-deepseek", "writing_effort": "medium"}).status_code == 400
    assert client.put("/api/settings", json={"writing_model": "antigravity-helium",
                                             "default_repository": "owner/missing"}).status_code == 400
    saved = client.put("/api/settings", json={"writing_model": "antigravity-helium",
                                              "writing_effort": "high",
                                              "default_repository": "app"}).json()
    assert saved["default_repository"] == "owner/app" and saved["updated_at"]
    assert saved["writing_effort"] == "high"
    assert "operator" not in str(saved)  # single shared Basic Auth login: no actor is recorded
    assert client.get("/api/settings").json()["default_repository"] == "owner/app"
    cleared = client.put("/api/settings", json={"writing_model": "antigravity-helium",
                                                "default_repository": None}).json()
    assert cleared["default_repository"] is None  # cleared stays cleared; it is not re-seeded
    assert client.get("/api/settings").json()["default_repository"] is None


def test_saved_model_that_is_no_longer_offered_stays_visible_but_unready(client):
    client.store.save_factory_settings("codex-luna", None)
    view = client.get("/api/settings").json()
    codex = next(o for o in view["options"] if o["id"] == "codex-luna")
    assert view["writing_model"] == "codex-luna" and codex["provider_ready"] is False


def test_settings_view_and_save_carry_no_retired_prompt_fields(client):
    view = client.get("/api/settings").json()
    for field in ("issue_improvement_prompt", "issue_improvement_default", "work_on_issues_template"):
        assert field not in view
    saved = client.put("/api/settings", json={
        "writing_model": "antigravity-helium",
        "default_repository": "owner/app",
        "issue_improvement_prompt": "Retired prompt",
        "work_on_issues_template": "Retired template",
    })
    assert saved.status_code == 200
    body = saved.json()
    for field in ("issue_improvement_prompt", "issue_improvement_default", "work_on_issues_template"):
        assert field not in body
    stored = client.store.get_factory_settings().model_dump()
    assert "issue_improvement_prompt" not in stored and "work_on_issues_template" not in stored
    assert "prompts" not in client.store.get_agent_config()[0]


def test_a_stored_record_with_retired_prompt_fields_loads_ignored(client):
    import json

    raw = {
        "writing_model": "codex-luna", "default_repository": "owner/app", "default_repository_set": True,
        "issue_improvement_prompt": "Old prompt", "work_on_issues_template": "Old {{issues}}",
    }
    with client.store._tx() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO singletons (name, updated_at, data_json) VALUES (?, ?, ?)",
            ("factory_settings", "2026-12-01T00:00:00+00:00", json.dumps(raw)),
        )
    view = client.get("/api/settings")
    assert view.status_code == 200
    body = view.json()
    assert body["writing_model"] == "codex-luna" and body["default_repository"] == "owner/app"
    assert all(field not in body for field in ("issue_improvement_prompt", "issue_improvement_default", "work_on_issues_template"))


def test_apply_endpoint_reports_each_running_sandbox(client):
    client.store.save_factory_settings("codex-luna", None)
    with patch.object(_apply, "apply_to_running", return_value=[{"sandbox_id": "sb-1", "status": "applied"}]) as run, \
         patch("sandbox.writing_model._routes.apply_to_running", create=True):
        response = client.post("/api/settings/apply")
    assert response.status_code == 200
    assert response.json() == {"results": [{"sandbox_id": "sb-1", "status": "applied"}]}
    run.assert_called_once_with("codex-luna")


def sandbox_returning(output):
    process = MagicMock()
    process.stdout.read.return_value = output
    process.wait.return_value = 0
    sandbox = MagicMock()
    sandbox.exec.return_value = process
    return sandbox


def test_apply_to_sandbox_runs_the_shared_script_and_parses_the_last_line():
    from sandbox.agent_config._core import load_default

    entry = next(row for row in load_default()["models"]["writing"] if row["id"] == "claude-haiku")
    sandbox = sandbox_returning('noise\n{"ok": true, "changed": true, "message": "done"}\n')
    result = _apply.apply_to_sandbox(sandbox, entry)
    assert result == {"ok": True, "changed": True, "message": "done"}
    args = sandbox.exec.call_args.args
    assert args[:2] == ("python3", "-c") and args[3:] == ("apply", json.dumps(entry))
    assert "def main" in args[2]
    garbled = _apply.apply_to_sandbox(sandbox_returning("traceback"), entry)
    assert garbled["ok"] is False


def test_apply_to_running_classifies_every_outcome(client):
    infos = [{"id": f"sb-{i}", "name": f"n{i}", "profile": "p", "running": True} for i in range(5)]
    infos.append({"id": "stopped", "name": "x", "profile": "p", "running": False})
    results = {
        "sb-0": {"ok": True, "changed": True, "message": "set", "applied": ["writing_model"]},
        "sb-1": {"ok": True, "changed": False, "message": "same", "applied": ["/etc/codex/config.toml"]},
        "sb-2": {"ok": False, "changed": False, "message": "T3 settings.json does not exist yet", "applied": []},
        "sb-3": {"ok": False, "changed": False, "message": "Writing Model X is not usable", "applied": []},
    }

    def lookup(sandbox_id, profile):
        if sandbox_id == "sb-4":
            return None, profile, "gone"
        return sandbox_returning(json.dumps(results[sandbox_id])), profile, None

    with patch("sandbox.lifecycle.get_sandboxes", return_value=infos), \
         patch("sandbox.lifecycle.lookup_sandbox", side_effect=lookup):
        rows = _apply.apply_to_running("codex-luna")
    assert {r["sandbox_id"]: r["status"] for r in rows} == {
        "sb-0": "applied", "sb-1": "unchanged", "sb-2": "no_t3", "sb-3": "skipped", "sb-4": "unreachable"}


def test_legacy_settings_apply_route_preserves_response_shape(client):
    """The legacy route adapter must preserve these row fields and messages."""
    cases = [
        ({"ok": True, "changed": True, "message": "Writing Model Codex selected", "applied": ["writing_model"]}, "applied"),
        ({"ok": True, "changed": False, "message": "Writing Model already selected", "applied": []}, "unchanged"),
        ({"ok": False, "changed": False, "message": "T3 settings.json does not exist yet", "applied": []}, "no_t3"),
        ({"ok": False, "changed": False, "message": "Writing Model X is not usable", "applied": []}, "skipped"),
    ]
    infos = [{"id": "sb-1", "name": "dev", "profile": "p", "running": True}]
    for result, status in cases:
        with patch("sandbox.lifecycle.get_sandboxes", return_value=infos), \
             patch("sandbox.lifecycle.lookup_sandbox", return_value=(sandbox_returning(json.dumps(result)), "p", None)):
            response = client.post("/api/settings/apply")
        assert response.status_code == 200
        assert response.json() == {"results": [{
            "sandbox_id": "sb-1", "name": "dev", "profile": "p",
            "status": status, "message": result["message"],
        }]}
    with patch("sandbox.lifecycle.get_sandboxes", return_value=infos), \
         patch("sandbox.lifecycle.lookup_sandbox", return_value=(None, "p", "gone")):
        response = client.post("/api/settings/apply")
    assert response.status_code == 200
    assert response.json() == {"results": [{
        "sandbox_id": "sb-1", "name": "dev", "profile": "p",
        "status": "unreachable", "message": "gone",
    }]}


def test_launch_entry_is_read_directly_inside_the_backend(client, monkeypatch):
    monkeypatch.setenv("FACTORY_BACKEND_LOCAL", "1")
    client.store.save_factory_settings("claude-haiku", None)
    assert writing_model.resolve_launch_entry({}) == ("claude-haiku", None)


def test_cli_launch_fetches_settings_and_uses_the_default_when_unreachable(monkeypatch):
    from sandbox.agent_config._core import load_default, yaml_text

    monkeypatch.delenv("FACTORY_BACKEND_LOCAL", raising=False)
    config = {"MODAL_SANDBOX_ENDPOINT_URL": "https://factory.example/", "WEB_UI_USERNAME": "u", "WEB_UI_PASSWORD": "p"}
    reply = MagicMock()
    spec = load_default()
    spec["writing_model"] = {"selected": "opencode-go-deepseek", "effort": "high"}
    reply.json.return_value = {"yaml": yaml_text(spec)}
    with patch("modal.is_local", return_value=True), patch("httpx.get", return_value=reply) as get:
        assert writing_model.resolve_launch_entry(config) == ("opencode-go-deepseek", None)
    assert get.call_args.args[0] == "https://factory.example/api/agent-config"
    with patch("modal.is_local", return_value=True), patch("httpx.get", side_effect=OSError("down")):
        entry, note = writing_model.resolve_launch_entry(config)
    assert entry == "antigravity-helium" and "using the Built-in Default" in note
    with patch("modal.is_local", return_value=True):
        assert writing_model.resolve_launch_entry({})[0] == "antigravity-helium"


def test_apply_on_launch_never_fails_the_launch():
    logs = []
    with patch("sandbox.antigravity._warmup.warm_up_on_launch"), \
         patch.object(_apply, "resolve_launch_entry", side_effect=RuntimeError("boom")):
        _apply.apply_on_launch(MagicMock(), {}, logs.append)
    assert logs and "not applied" in logs[0]
    logs.clear()
    with patch("sandbox.antigravity._warmup.warm_up_on_launch"), \
         patch.object(_apply, "resolve_launch_entry", return_value=("codex-luna", "note")), \
         patch.object(_apply, "apply_to_sandbox", return_value={"message": "Writing Model Codex selected"}) as apply:
        _apply.apply_on_launch(MagicMock(), {}, logs.append)
    assert apply.call_args.kwargs == {"wait_secs": 30}
    assert logs == ["ℹ️ note", "✍️ Writing Model Codex selected"]
