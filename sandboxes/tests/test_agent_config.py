"""Core Orchestration Spec registry, defaults, persistence and migration contracts."""
import json
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sandbox.agent_config._core import load_default, section_hash, validate_document
from sandbox.apps._store import FactoryStateStore
from sandbox.model_fallback._models import Policy
from sandbox.agent_config._compiler import compile_claude_subagent_model
from sandbox.writing_model._settings import DEFAULT_ISSUE_IMPROVEMENT_PROMPT, DEFAULT_WORK_ON_ISSUES_TEMPLATE
from sandbox.agent_config._routes import get_schema, validate_agent_config, YamlDocument
from sandbox.agent_config._core import yaml_text
from sandbox.agent_config import _routes
from sandbox.agent_config._models import Section, validate_registry
from pathlib import Path


def test_registry_and_builtin_default_validate():
    default = load_default()
    assert set(default) == {"subagents", "t3", "models", "writing_model", "fallback", "prompts", "opencode"}
    assert default["subagents"]["force_subagent_model"] == "claude-haiku-5-5"
    assert default["t3"]["default_thread_env_mode"] == "worktree"
    assert default["writing_model"]["selected"] == "antigravity-hydrogen-low"
    assert all(isinstance(section_hash(value), str) for value in default.values())


def test_builtin_default_characterizes_every_migrated_source():
    default = load_default()
    assert compile_claude_subagent_model(default) == default["subagents"]["force_subagent_model"]
    assert default["subagents"]["roles"]["default"]["delegate"] == {
        "provider": "codex", "model": "gpt-6-luna", "effort": "xhigh"
    }
    assert default["subagents"]["roles"]["lookup"]["delegate"]["effort"] == "medium"
    assert default["subagents"]["roles"]["default"]["fallback"] == [
        {"provider": "claude", "model": "claude-haiku-5-5", "effort": "medium"}
    ]
    assert default["t3"]["default_thread_env_mode"] == "worktree"
    assert default["t3"]["favorites"] == [
        {"provider": "opencode", "model": "opencode-go/deepseek-v4.1-flash"}
    ]
    assert len(default["t3"]["models"]) == 13
    assert default["writing_model"]["selected"] == "antigravity-hydrogen-low"
    assert [entry["id"] for entry in default["models"]["writing"]] == [
        "antigravity-hydrogen-low", "codex-luna", "claude-haiku", "opencode-mimo-free",
        "opencode-go-deepseek",
    ]
    assert len(default["models"]["builder"]) == 6
    assert [(entry["provider"], entry["model"]) for entry in default["models"]["builder"][3:]] == [
        ("opencode", "default"), ("codex", "gpt-5.4"), ("claudeAgent", "claude-opus-5-5")
    ]
    assert default["prompts"]["work_on_issues_template"] == DEFAULT_WORK_ON_ISSUES_TEMPLATE
    assert default["prompts"]["issue_improvement_prompt"] == DEFAULT_ISSUE_IMPROVEMENT_PROMPT
    assert default["fallback"] == Policy().model_dump(mode="json")
    assert default["opencode"]["settings"]["mcp"]["exa"]["headers"]["x-api-key"] == "{env:EXA_API_KEY}"
    assert default["opencode"]["settings"]["mcp"]["context7"]["headers"]["CONTEXT7_API_KEY"] == "{env:CONTEXT7_API_KEY}"
    assert default["opencode"]["settings"]["provider"]["opencode-go"]["env"] == ["{env:OPENCODE_GO_API_KEY}"]
    assert default["opencode"]["settings"]["websearch"] == {"provider": "exa"}


def test_registry_rejects_duplicate_names_and_missing_models():
    with pytest.raises(ValueError, match="unique"):
        validate_registry((Section("same", type("Model", (), {}), "One", "one"),
                           Section("same", type("Model", (), {}), "Two", "two")))
    with pytest.raises(ValueError, match="Pydantic model"):
        validate_registry((Section("missing", dict, "Missing", "no model"),))


def test_builtin_t3_defaults_match_the_repository_file_and_agent_compilers():
    from sandbox.agent_config._compiler import compile_claude, compile_codex, compile_t3_defaults

    default = load_default()
    root = Path(__file__).resolve().parents[2]
    t3 = (root / "t3.json").read_text()
    assert json.loads(t3)["defaultThreadEnvMode"] == compile_t3_defaults(default)["defaultThreadEnvMode"]
    codex = compile_codex(default)
    claude = compile_claude(default)
    for source in (codex, claude):
        assert '"providerInstanceId":"codex","model":"gpt-6-luna","options":{"reasoningEffort":"xhigh"}' in source
        assert '"providerInstanceId":"claudeAgent","model":"claude-haiku-5-5"' in source


def test_unknown_section_and_literal_opencode_secret_are_refused():
    default = load_default()
    with pytest.raises(ValueError, match="unknown section"):
        validate_document({**default, "unknown": {}})
    bad = {**default, "opencode": {"settings": {"mcp": {"x": {"headers": {"key": "literal"}}}}}}
    with pytest.raises(ValueError, match="env:NAME"):
        validate_document(bad)


def test_store_imports_legacy_values_once_and_tracks_custom_sections(tmp_path):
    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    defaults = load_default()
    store.save_factory_settings(
        "codex-luna", None, "custom template", defaults["prompts"]["issue_improvement_prompt"]
    )
    store.save_fallback_policy(Policy(enabled=True))
    effective, state = store.get_agent_config()
    assert effective["writing_model"]["selected"] == "codex-luna"
    assert effective["prompts"]["work_on_issues_template"] == "custom template"
    assert state["writing_model"]["state"] == "customized"
    assert state["prompts"]["state"] == "customized"
    assert state["fallback"]["state"] == "customized"
    store.reset_agent_config_section("writing_model")
    assert store.get_agent_config()[1]["writing_model"]["state"] == "following"


def test_legacy_values_equal_to_builtin_remain_following(tmp_path):
    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    store.save_factory_settings("antigravity-hydrogen-low", None, None, None)
    store.save_fallback_policy(Policy())
    _, states = store.get_agent_config()
    assert states["writing_model"]["state"] == "following"
    assert states["prompts"]["state"] == "following"
    assert states["fallback"]["state"] == "following"


def test_legacy_writing_model_prompts_and_fallback_saves_update_the_spec(tmp_path):
    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    store.get_agent_config()
    store.save_factory_settings("codex-luna", None, "Updated work template", "Updated issue prompt")
    policy = Policy(enabled=True, rules=[{
        "provider": "codex", "model": "primary",
        "sequence": [{"provider": "codex", "instance_id": "codex", "model": "secondary"}],
    }])
    store.save_fallback_policy(policy)

    document, _ = store.get_agent_config()
    assert document["writing_model"]["selected"] == "codex-luna"
    assert document["prompts"]["work_on_issues_template"] == "Updated work template"
    assert document["prompts"]["issue_improvement_prompt"] == "Updated issue prompt"
    assert document["fallback"] == policy.model_dump(mode="json")


def test_noop_save_follows_default_and_hash_drift_is_reported(tmp_path, monkeypatch):
    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    default = load_default()
    store.save_agent_config({"writing_model": default["writing_model"]})
    assert store.get_agent_config()[1]["writing_model"]["state"] == "following"
    store.save_agent_config({"writing_model": {"selected": "codex-luna"}})
    from sandbox.agent_config import _state
    changed = {**default, "writing_model": {"selected": "codex-luna"}}
    monkeypatch.setattr(_state, "load_default", lambda: changed)
    assert store.get_agent_config()[1]["writing_model"]["default_changed"] is True


def test_schema_and_validate_routes_are_registry_derived():
    schema = get_schema()
    assert [section["name"] for section in schema["sections"]] == list(load_default())
    assert "selected" in schema["sections"][3]["schema"]["properties"]
    assert "description" in schema["sections"][3]["schema"]["properties"]["selected"]
    assert validate_agent_config(YamlDocument(yaml=yaml_text(load_default()))) == {"valid": True, "errors": []}


def test_invalid_multi_section_save_leaves_all_sections_unchanged(tmp_path):
    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    before, _ = store.get_agent_config()
    with pytest.raises(ValueError, match="unknown provider"):
        store.save_agent_config({
            "writing_model": {"selected": "codex-luna"},
            "subagents": {"roles": {"default": {
                "delegate": {"provider": "missing", "model": "x", "effort": "low"},
                "fallback": [],
            }}, "force_subagent_model": "off"},
        })
    after, _ = store.get_agent_config()
    assert after == before


def test_http_routes_read_validate_save_atomically_and_reset(tmp_path, monkeypatch):
    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    monkeypatch.setattr(_routes, "_store", lambda: store)
    app = FastAPI()
    app.include_router(_routes.router)
    client = TestClient(app)
    read = client.get("/api/agent-config")
    assert read.status_code == 200
    read_body = read.json()
    assert read_body["yaml"] and read_body["sections"]
    assert read_body["document"]["subagents"]
    assert read_body["default_document"]["subagents"]
    assert "subagents:" in read_body["default_yaml"]
    assert "subagents:" in read_body["section_yaml"]["subagents"]
    payload = {
        "sections": {
            "writing_model": {"selected": "codex-luna"},
            "subagents": {"roles": {"default": {
                "delegate": {"provider": "missing", "model": "x", "effort": "low"},
            }}, "force_subagent_model": "off"},
        }
    }
    failed = client.put("/api/agent-config", json=payload)
    assert failed.status_code == 400
    assert failed.json()["detail"]["errors"][0]["section"] == "subagents"
    assert client.get("/api/agent-config").json()["sections"]["writing_model"]["state"] == "following"
    valid = client.put("/api/agent-config", json={"sections": {"writing_model": {"selected": "codex-luna"}}})
    assert valid.status_code == 200
    assert valid.json()["sections"]["writing_model"]["state"] == "customized"
    assert valid.json()["document"]["writing_model"]["selected"] == "codex-luna"
    reset = client.post("/api/agent-config/sections/writing_model/reset").json()
    assert reset["sections"]["writing_model"]["state"] == "following"
    assert reset["document"]["writing_model"] == reset["default_document"]["writing_model"]

    from sandbox.agent_config import _apply
    results = [{
        "sandbox": {"id": "sbx-1", "name": "builder"}, "ok": True, "applied": ["writing_model"],
        "needs_new_session": ["subagents"], "needs_relaunch": ["opencode"], "needs_new_sandbox": ["t3"],
    }]
    monkeypatch.setattr(_apply, "apply_to_running", lambda document: results)
    assert client.post("/api/agent-config/apply").json() == {"results": results}


def _stored_record(store):
    from sandbox.agent_config._models import AgentConfigRecord

    with store._tx(read_only=True) as conn:
        return store._db_get_singleton(conn, "agent_config", AgentConfigRecord)


def test_saving_other_sections_keeps_the_default_changed_flag(tmp_path, monkeypatch):
    from sandbox.agent_config import _state

    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    default = load_default()
    custom_prompts = {**default["prompts"], "work_on_issues_template": "custom template"}
    store.save_agent_config({"prompts": custom_prompts})
    before = _stored_record(store).sections["prompts"]

    moved = {**default, "prompts": {**default["prompts"], "issue_improvement_prompt": "A newer default prompt"}}
    monkeypatch.setattr(_state, "load_default", lambda: moved)
    assert store.get_agent_config()[1]["prompts"]["default_changed"] is True

    # The raw editor saves the whole document; only the fallback section changes.
    document, _ = store.get_agent_config()
    document["fallback"] = Policy(enabled=True).model_dump(mode="json")
    store.save_agent_config(document, replace=True)
    _, states = store.get_agent_config()
    assert states["fallback"]["state"] == "customized"
    assert states["prompts"]["default_changed"] is True
    assert _stored_record(store).sections["prompts"] == before

    # The legacy Settings route re-sends the effective prompts and must not clear the flag either.
    store.save_factory_settings(
        "codex-luna", None, custom_prompts["work_on_issues_template"], custom_prompts["issue_improvement_prompt"]
    )
    assert store.get_agent_config()[1]["prompts"]["default_changed"] is True
    assert _stored_record(store).sections["prompts"] == before

    # Changing the section itself is a new save: it is stamped against the current default.
    store.save_agent_config({"prompts": {**custom_prompts, "work_on_issues_template": "edited again"}})
    assert store.get_agent_config()[1]["prompts"]["default_changed"] is False


def test_keep_section_route_clears_default_changed_and_preserves_custom_copy(tmp_path, monkeypatch):
    from sandbox.agent_config import _state

    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    monkeypatch.setattr(_routes, "_store", lambda: store)
    default = load_default()
    custom_prompts = {**default["prompts"], "work_on_issues_template": "custom operator template"}
    store.save_agent_config({"prompts": custom_prompts})

    moved = {**default, "prompts": {**default["prompts"], "issue_improvement_prompt": "Newer built-in prompt"}}
    monkeypatch.setattr(_state, "load_default", lambda: moved)
    monkeypatch.setattr(_routes, "load_default", lambda: moved)

    app = FastAPI()
    app.include_router(_routes.router)
    client = TestClient(app)

    assert client.get("/api/agent-config").json()["sections"]["prompts"]["default_changed"] is True
    kept = client.post("/api/agent-config/sections/prompts/keep")
    assert kept.status_code == 200
    body = kept.json()
    assert body["sections"]["prompts"] == {"state": "customized", "default_changed": False}
    assert body["document"]["prompts"]["work_on_issues_template"] == "custom operator template"
    assert client.post("/api/agent-config/sections/unknown/keep").status_code == 404
