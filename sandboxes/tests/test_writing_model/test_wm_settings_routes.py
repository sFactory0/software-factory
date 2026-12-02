"""Factory Settings API, launch-time resolution, and applying the Writing Model to sandboxes."""

import base64
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
import pytest

from sandbox.apps import CachedGitHubRepo, RepositoryCatalogCache
from sandbox.apps._store import FactoryStateStore, set_default_store
from sandbox.quotas._models import QuotaState, ProfileResult
from sandbox.web import app
from sandbox import writing_model
from sandbox.writing_model import _apply


@pytest.fixture
def client(tmp_path, monkeypatch):
    store = FactoryStateStore(root_dir=tmp_path)
    store.save_repo_catalog(RepositoryCatalogCache(org="owner", repos=[
        CachedGitHubRepo(full_name=f"owner/{n}", owner="owner", name=n) for n in ("software-factory", "app")]))
    set_default_store(store)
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
        assert anonymous.patch("/api/settings", json={"writing_model": "codex-luna"}).status_code == 401


def test_defaults_seed_the_repository_and_offer_only_configured_providers(client):
    view = client.get("/api/settings").json()
    assert view["writing_model"] == "antigravity-hydrogen-low"
    assert view["default_repository"] == "owner/software-factory"
    assert view["updated_at"] is None and view["org"] == "owner"
    assert [o["id"] for o in view["options"]] == ["antigravity-hydrogen-low"]


def test_gating_and_issue_readiness_from_profile_b_observations(client, monkeypatch):
    monkeypatch.setenv("CODEX_PROFILE_VOLUME_PREFIX", "p")
    monkeypatch.setenv("CLAUDE_PROFILE_VOLUME_PREFIX", "p")
    monkeypatch.setenv("OPENCODE_GO_API_KEY", "k")
    options = {o["id"]: o for o in client.get("/api/settings").json()["options"]}
    assert set(options) == {"antigravity-hydrogen-low", "codex-luna", "claude-haiku", "opencode-mimo-free"}
    assert options["codex-luna"]["provider"] == "codex" and options["claude-haiku"]["provider"] == "claudeAgent"
    assert options["codex-luna"]["issues_ready"] and "not been checked" in options["codex-luna"]["issues_detail"]
    state = QuotaState(profiles=[
        ProfileResult(provider="codex", profile="B", action="error", error="Codex B is unavailable")])
    with patch.object(FactoryStateStore, "get_quota_state", return_value=state):
        options = {o["id"]: o for o in client.get("/api/settings").json()["options"]}
    assert options["codex-luna"]["issues_ready"] is False and "unavailable" in options["codex-luna"]["issues_detail"]
    assert options["opencode-mimo-free"]["issues_ready"] is True


def test_save_validates_persists_and_allows_clearing_the_default_repository(client):
    assert client.put("/api/settings", json={"writing_model": "nope"}).status_code == 400
    assert client.put("/api/settings", json={"writing_model": "antigravity-hydrogen-low",
                                             "default_repository": "owner/missing"}).status_code == 400
    saved = client.put("/api/settings", json={"writing_model": "antigravity-hydrogen-low",
                                              "default_repository": "app"}).json()
    assert saved["default_repository"] == "owner/app" and saved["updated_at"]
    assert "operator" not in str(saved)  # single shared Basic Auth login: no actor is recorded
    assert client.get("/api/settings").json()["default_repository"] == "owner/app"
    cleared = client.put("/api/settings", json={"writing_model": "antigravity-hydrogen-low",
                                                "default_repository": None}).json()
    assert cleared["default_repository"] is None  # cleared stays cleared; it is not re-seeded
    assert client.get("/api/settings").json()["default_repository"] is None


def test_saved_model_that_is_no_longer_offered_stays_visible_but_unready(client):
    client.store.save_factory_settings("codex-luna", None)
    view = client.get("/api/settings").json()
    codex = next(o for o in view["options"] if o["id"] == "codex-luna")
    assert view["writing_model"] == "codex-luna" and codex["issues_ready"] is False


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
    sandbox = MagicMock()
    sandbox.exec.return_value = process
    return sandbox


def test_apply_to_sandbox_runs_the_shared_script_and_parses_the_last_line():
    sandbox = sandbox_returning('noise\n{"ok": true, "changed": true, "message": "done"}\n')
    result = _apply.apply_to_sandbox(sandbox, "claude-haiku")
    assert result == {"ok": True, "changed": True, "message": "done"}
    args = sandbox.exec.call_args.args
    assert args[:2] == ("python3", "-c") and args[3:] == ("apply", "claude-haiku")
    assert "def main" in args[2]
    garbled = _apply.apply_to_sandbox(sandbox_returning("traceback"), "claude-haiku")
    assert garbled["ok"] is False


def test_apply_to_running_classifies_every_outcome():
    infos = [{"id": f"sb-{i}", "name": f"n{i}", "profile": "p", "running": True} for i in range(5)]
    infos.append({"id": "stopped", "name": "x", "profile": "p", "running": False})
    results = {
        "sb-0": {"ok": True, "changed": True, "message": "set"},
        "sb-1": {"ok": True, "changed": False, "message": "same"},
        "sb-2": {"ok": False, "changed": False, "message": "T3 settings.json does not exist yet"},
        "sb-3": {"ok": False, "changed": False, "message": "Writing Model X is not usable"},
    }

    def lookup(sandbox_id, profile):
        return (None, profile, "gone") if sandbox_id == "sb-4" else (SimpleNamespace(id=sandbox_id), profile, None)

    with patch("sandbox.lifecycle.get_sandboxes", return_value=infos), \
         patch("sandbox.lifecycle.lookup_sandbox", side_effect=lookup), \
         patch.object(_apply, "apply_to_sandbox", side_effect=lambda sb, entry: results[sb.id]):
        rows = _apply.apply_to_running("codex-luna")
    assert {r["sandbox_id"]: r["status"] for r in rows} == {
        "sb-0": "applied", "sb-1": "unchanged", "sb-2": "no_t3", "sb-3": "skipped", "sb-4": "unreachable"}


def test_launch_entry_is_read_directly_inside_the_backend(client, monkeypatch):
    monkeypatch.setenv("FACTORY_BACKEND_LOCAL", "1")
    client.store.save_factory_settings("claude-haiku", None)
    assert writing_model.resolve_launch_entry({}) == ("claude-haiku", None)


def test_cli_launch_fetches_settings_and_uses_the_default_when_unreachable(monkeypatch):
    monkeypatch.delenv("FACTORY_BACKEND_LOCAL", raising=False)
    config = {"MODAL_SANDBOX_ENDPOINT_URL": "https://factory.example/", "WEB_UI_USERNAME": "u", "WEB_UI_PASSWORD": "p"}
    reply = MagicMock()
    reply.json.return_value = {"writing_model": "opencode-mimo-free"}
    with patch("modal.is_local", return_value=True), patch("httpx.get", return_value=reply) as get:
        assert writing_model.resolve_launch_entry(config) == ("opencode-mimo-free", None)
    assert get.call_args.args[0] == "https://factory.example/api/settings"
    with patch("modal.is_local", return_value=True), patch("httpx.get", side_effect=OSError("down")):
        entry, note = writing_model.resolve_launch_entry(config)
    assert entry == "antigravity-hydrogen-low" and "using the built-in Writing Model default" in note
    with patch("modal.is_local", return_value=True):
        assert writing_model.resolve_launch_entry({})[0] == "antigravity-hydrogen-low"


def test_apply_on_launch_never_fails_the_launch():
    logs = []
    with patch.object(_apply, "resolve_launch_entry", side_effect=RuntimeError("boom")):
        _apply.apply_on_launch(MagicMock(), {}, logs.append)
    assert logs and "not applied" in logs[0]
    logs.clear()
    with patch.object(_apply, "resolve_launch_entry", return_value=("codex-luna", "note")), \
         patch.object(_apply, "apply_to_sandbox", return_value={"message": "Writing Model Codex selected"}) as apply:
        _apply.apply_on_launch(MagicMock(), {}, logs.append)
    assert apply.call_args.kwargs == {"wait_secs": 30}
    assert logs == ["ℹ️ note", "✍️ Writing Model Codex selected"]


def test_category_patch_preserves_other_categories_and_the_seeded_repository(client):
    changed = client.patch("/api/settings", json={"issue_improvement_prompt": "Keep my edits."})
    assert changed.status_code == 200
    assert changed.json()["default_repository"] == "owner/software-factory"
    assert not client.store.get_factory_settings().default_repository_set
    assert changed.json()["issue_improvement_prompt"] == "Keep my edits."
    client.patch("/api/settings", json={"writing_model": "codex-luna", "default_repository": "owner/app"})
    # A prompt form opened before the General save submits no stale General values.
    latest = client.patch("/api/settings", json={"work_on_issues_template": "Work {{issues}}"}).json()
    assert latest["writing_model"] == "codex-luna"
    assert latest["default_repository"] == "owner/app"
    assert latest["issue_improvement_prompt"] == "Keep my edits."
    assert latest["work_on_issues_template"] == "Work {{issues}}"
    cleared = client.patch("/api/settings", json={"default_repository": None}).json()
    assert cleared["default_repository"] is None
    assert cleared["work_on_issues_template"] == "Work {{issues}}"


@pytest.mark.parametrize("payload", [{}, {"writing_model": None}, {"writing_model": "missing"},
                                    {"default_repository": "owner/missing"}, {"work_on_issues_template": " "},
                                    {"issue_improvement_prompt": "x" * 8001}])
def test_category_patch_rejects_invalid_input_without_mutation(client, payload):
    before = client.store.get_factory_settings()
    assert client.patch("/api/settings", json=payload).status_code in (400, 422)
    assert client.store.get_factory_settings() == before
