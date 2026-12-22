"""Core Orchestration Spec registry, defaults, persistence and migration contracts."""
import json
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sandbox.agent_config._core import load_default, section_hash, validate_document
from sandbox.apps._store import FactoryStateStore
from sandbox.model_fallback._models import Policy
from sandbox.writing_model._settings import DEFAULT_ISSUE_IMPROVEMENT_PROMPT, DEFAULT_WORK_ON_ISSUES_TEMPLATE
from sandbox.agent_config._routes import get_schema, validate_agent_config, YamlDocument
from sandbox.agent_config._core import yaml_text
from sandbox.agent_config import _routes
from sandbox.agent_config._models import Section, validate_registry
from pathlib import Path

pytestmark = pytest.mark.slow_sandbox


def test_registry_and_builtin_default_validate():
    default = load_default()
    assert set(default) == {"t3", "models", "writing_model", "fallback", "prompts", "opencode"}
    assert default["t3"]["default_thread_env_mode"] == "worktree"
    assert default["t3"]["auto_settle"] == {
        "inactive_days": None, "on_merge": False, "keep_pull_requests": False,
    }
    assert default["writing_model"] == {"selected": "antigravity-hydrogen", "effort": "low"}
    assert all(isinstance(section_hash(value), str) for value in default.values())


def test_builtin_default_characterizes_every_migrated_source():
    default = load_default()
    assert default["t3"]["default_thread_env_mode"] == "worktree"
    assert default["t3"]["favorites"] == [
        {"provider": "opencode", "model": "opencode-go/deepseek-v4.1-flash"},
        {"provider": "codex", "model": "gpt-6.1-sol"},
        {"provider": "claudeAgent", "model": "claude-sonnet-5-5"},
        {"provider": "claudeAgent", "model": "claude-haiku-5-5"},
        {"provider": "antigravity", "model": "gemini-4-hydrogen"},
        {"provider": "antigravity-m47", "model": "gemini-4-hydrogen"},
        {"provider": "antigravity-mgh", "model": "gemini-4-hydrogen"},
    ]
    assert len(default["t3"]["models"]) == 13
    opencode_t3 = next(
        entry for entry in default["t3"]["models"] if entry["provider"] == "opencode"
    )
    assert opencode_t3 == {
        "provider": "opencode",
        "model": "opencode-go/deepseek-v4.1-flash",
        "label": "OpenCode Go · DeepSeek V4.1 Flash 1214",
        "option_key": "variant",
        "options": ["low", "high", "max"],
        "default_option": "high",
    }
    assert all(entry["model"] != "gemini-3.8-flash" for entry in default["t3"]["models"])
    assert default["writing_model"] == {"selected": "antigravity-hydrogen", "effort": "low"}
    assert [entry["id"] for entry in default["models"]["writing"]] == [
        "antigravity-hydrogen", "codex-luna", "claude-haiku", "opencode-go-deepseek",
    ]
    efforts_by_id = {entry["id"]: entry for entry in default["models"]["writing"]}
    assert efforts_by_id["antigravity-hydrogen"]["efforts"] == ["low", "medium", "high", "xhigh"]
    assert efforts_by_id["codex-luna"]["efforts"] == ["low", "medium", "high", "xhigh", "max"]
    assert efforts_by_id["claude-haiku"]["efforts"] == ["low", "medium", "high", "xhigh", "max", "ultrathink"]
    assert efforts_by_id["opencode-go-deepseek"]["efforts"] == ["low", "high", "max"]
    assert efforts_by_id["opencode-go-deepseek"]["default_effort"] == "high"
    assert len(default["models"]["builder"]) == 5
    assert all(entry["model"] != "gemini-3.8-flash" for entry in default["models"]["builder"])
    assert [(entry["provider"], entry["model"]) for entry in default["models"]["builder"][2:]] == [
        ("opencode", "default"), ("codex", "gpt-5.4"), ("claudeAgent", "claude-opus-5-5")
    ]
    assert default["prompts"]["work_on_issues_template"] == DEFAULT_WORK_ON_ISSUES_TEMPLATE
    assert default["prompts"]["issue_improvement_prompt"] == DEFAULT_ISSUE_IMPROVEMENT_PROMPT
    assert default["fallback"] == Policy().model_dump(mode="json")
    assert "exa" not in default["opencode"]["settings"]["mcp"]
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
    assert "gpt-6-luna" not in codex and "gpt-6-luna" not in claude
    assert "claude-haiku-5-5" not in codex and "claude-haiku-5-5" not in claude
    assert "[agents]" not in codex
    assert "providerInstanceId" not in claude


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
    store.save_factory_settings("antigravity-hydrogen", None, None, None)
    store.save_fallback_policy(Policy())
    _, states = store.get_agent_config()
    assert states["writing_model"]["state"] == "following"
    assert states["prompts"]["state"] == "following"
    assert states["fallback"]["state"] == "following"


def test_saved_subagents_section_is_dropped_on_read_and_cannot_be_saved_again(tmp_path):
    from sandbox.agent_config._models import AgentConfigRecord, CustomizedSection

    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    retired = {
        "roles": {"default": {"delegate": {
            "provider": "codex", "model": "gpt-6-luna", "effort": "xhigh",
        }}},
        "force_subagent_model": "claude-haiku-5-5",
    }
    record = AgentConfigRecord(migrated=True, sections={
        "subagents": CustomizedSection(
            content=retired, default_hash="old", saved_at="2026-01-01T00:00:00Z",
        ),
    })
    with store._tx() as conn:
        store._db_put_singleton(conn, "agent_config", record)

    effective, states = store.get_agent_config()
    assert "subagents" not in effective and "subagents" not in states
    assert "subagents" not in _stored_record(store).sections
    with pytest.raises(ValueError, match="Unknown section 'subagents'"):
        store.save_agent_config({"subagents": retired})


def test_legacy_hydrogen_low_normalizes_and_retired_mimo_does_not_block_other_sections(tmp_path):
    from sandbox.agent_config._models import AgentConfigRecord, CustomizedSection

    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    with store._tx() as conn:
        store._db_put_singleton(
            conn,
            "agent_config",
            AgentConfigRecord(
                migrated=True,
                sections={
                    "writing_model": CustomizedSection(
                        content={"selected": "antigravity-hydrogen-low"},
                        default_hash="old",
                        saved_at="2026-01-01T00:00:00Z",
                    )
                },
            ),
        )
    effective, _ = store.get_agent_config()
    assert effective["writing_model"] == {"selected": "antigravity-hydrogen", "effort": "low"}

    with store._tx() as conn:
        store._db_put_singleton(
            conn,
            "agent_config",
            AgentConfigRecord(
                migrated=True,
                sections={
                    "writing_model": CustomizedSection(
                        content={"selected": "opencode-mimo-free"},
                        default_hash="old",
                        saved_at="2026-01-01T00:00:00Z",
                    )
                },
            ),
        )
    with pytest.raises(ValueError, match="writing_model.selected"):
        store.save_agent_config({"writing_model": {"selected": "opencode-mimo-free"}})
    with pytest.raises(ValueError, match="writing_model.effort"):
        store.save_agent_config({"writing_model": {"selected": "opencode-go-deepseek", "effort": "medium"}})
    # Updating another section stays unblocked. The saved retired selection is left untouched while the
    # effective Writing Model falls back to the Built-in Default with a reason (ADR 0235 decision 5).
    updated_t3 = {**effective["t3"], "default_thread_env_mode": "local"}
    after, statuses = store.save_agent_config({"t3": updated_t3})
    assert after["writing_model"] == {"selected": "antigravity-hydrogen", "effort": "low"}
    assert statuses["writing_model"]["fallback"] == {
        "removed": "opencode-mimo-free", "to": "antigravity-hydrogen", "reason": "removed_from_built_in_catalog",
    }
    assert _stored_record(store).sections["writing_model"].content["selected"] == "opencode-mimo-free"
    assert after["t3"]["default_thread_env_mode"] == "local"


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
    schema = {section["name"]: section for section in get_schema()["sections"]}
    assert list(schema) == list(load_default())
    assert "selected" in schema["writing_model"]["schema"]["properties"]
    assert "description" in schema["writing_model"]["schema"]["properties"]["selected"]
    assert validate_agent_config(YamlDocument(yaml=yaml_text(load_default()))) == {"valid": True, "errors": []}


def test_invalid_multi_section_save_leaves_all_sections_unchanged(tmp_path):
    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    before, _ = store.get_agent_config()
    with pytest.raises(ValueError, match="unknown provider"):
        store.save_agent_config({
            "writing_model": {"selected": "codex-luna"},
            "fallback": {"enabled": True, "rules": [
                {"provider": "missing", "model": "x", "sequence": [
                    {"provider": "codex", "instance_id": "codex", "model": "secondary"},
                ]},
            ]},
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
    assert "subagents" not in read_body["document"]
    assert "subagents" not in read_body["default_document"]
    assert "subagents:" not in read_body["default_yaml"]
    payload = {
        "sections": {
            "writing_model": {"selected": "codex-luna"},
            "fallback": {"enabled": True, "rules": [
                {"provider": "missing", "model": "x", "sequence": [
                    {"provider": "codex", "instance_id": "codex", "model": "secondary"},
                ]},
            ]},
        }
    }
    failed = client.put("/api/agent-config", json=payload)
    assert failed.status_code == 400
    assert failed.json()["detail"]["errors"][0]["section"] == "fallback"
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
        "needs_new_session": ["/etc/codex/config.toml"], "needs_relaunch": ["opencode"], "needs_new_sandbox": ["t3"],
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


def test_opencode_model_is_appended_to_a_customized_t3_section_without_overwriting_choices(tmp_path):
    from sandbox.apps._store import FactoryStateStore
    from sandbox.agent_config._core import load_default

    factory = FactoryStateStore(root_dir=tmp_path / "factory")
    defaults = load_default()
    custom = {
        **defaults["t3"],
        "driver_order": ["codex", "claudeAgent"],
        "models": [entry for entry in defaults["t3"]["models"] if entry["provider"] == "codex"],
        "favorites": [{"provider": "codex", "model": "gpt-6-luna"}],
    }
    factory.save_agent_config({"t3": custom})
    effective, statuses = factory.get_agent_config()

    entries = effective["t3"]["models"]
    assert [entry["provider"] for entry in entries] == ["codex"] * 6 + ["opencode"]
    assert entries[-1] == next(
        entry
        for entry in defaults["t3"]["models"]
        if entry["provider"] == "opencode"
    )
    assert effective["t3"]["driver_order"] == ["codex", "claudeAgent"]
    assert effective["t3"]["favorites"] == [{"provider": "codex", "model": "gpt-6-luna"}]
    assert statuses["t3"]["state"] == "customized"

    # A second read is idempotent and does not append a duplicate.
    again, _ = factory.get_agent_config()
    assert [entry["provider"] for entry in again["t3"]["models"]] == ["codex"] * 6 + ["opencode"]

    # After the one-time amendment the operator may remove OpenCode again.
    removed = {**again["t3"], "models": [entry for entry in again["t3"]["models"] if entry["provider"] != "opencode"]}
    factory.save_agent_config({"t3": removed})
    final, _ = factory.get_agent_config()
    assert all(entry["provider"] != "opencode" for entry in final["t3"]["models"])
