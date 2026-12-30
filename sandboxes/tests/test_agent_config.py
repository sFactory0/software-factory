"""Core Orchestration Spec registry, defaults, persistence and migration contracts."""
import json
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sandbox.agent_config._core import load_default, normalize_legacy_writing_model, section_hash, validate_document
from sandbox.apps._store import FactoryStateStore
from sandbox.agent_config._routes import get_schema, validate_agent_config, YamlDocument
from sandbox.agent_config._core import yaml_text
from sandbox.agent_config import _routes
from sandbox.agent_config._models import Section, validate_registry
from pathlib import Path

pytestmark = pytest.mark.slow_sandbox


def test_registry_and_builtin_default_validate():
    default = load_default()
    assert set(default) == {"t3", "models", "writing_model", "opencode"}
    assert "prompts" not in default
    assert default["t3"]["default_thread_env_mode"] == "worktree"
    assert set(default["t3"]) == {"default_thread_env_mode", "auto_settle", "favorites"}
    assert default["t3"]["auto_settle"] == {
        "inactive_days": None, "on_merge": False, "keep_pull_requests": False,
    }
    assert default["writing_model"] == {"selected": "antigravity-helium", "effort": "low"}
    assert all(isinstance(section_hash(value), str) for value in default.values())


def test_builtin_default_characterizes_every_migrated_source():
    default = load_default()
    assert default["t3"]["default_thread_env_mode"] == "worktree"
    assert default["t3"]["favorites"] == [
        {"provider": "opencode", "model": "opencode-go/deepseek-v4.1-flash"},
        {"provider": "codex", "model": "gpt-6.1-sol"},
        {"provider": "claudeAgent", "model": "claude-sonnet-5-5"},
        {"provider": "claudeAgent", "model": "claude-haiku-5-5"},
        {"provider": "antigravity", "model": "gemini-helium"},
        {"provider": "antigravity-m47", "model": "gemini-helium"},
        {"provider": "antigravity-mgh", "model": "gemini-helium"},
    ]
    assert "driver_order" not in default["t3"] and "models" not in default["t3"]
    assert default["writing_model"] == {"selected": "antigravity-helium", "effort": "low"}
    assert set(default["models"]) == {"writing"}
    assert [entry["id"] for entry in default["models"]["writing"]] == [
        "antigravity-helium", "codex-luna", "claude-haiku", "opencode-go-deepseek", "opencode-go-hy4-flash",
    ]
    efforts_by_id = {entry["id"]: entry for entry in default["models"]["writing"]}
    assert efforts_by_id["antigravity-helium"]["efforts"] == ["low", "medium", "high", "xhigh"]
    assert efforts_by_id["codex-luna"]["efforts"] == ["low", "medium", "high", "xhigh", "max"]
    assert efforts_by_id["claude-haiku"]["efforts"] == ["low", "medium", "high", "xhigh", "max", "ultrathink"]
    assert efforts_by_id["opencode-go-deepseek"]["efforts"] == ["low", "high", "max"]
    assert efforts_by_id["opencode-go-deepseek"]["default_effort"] == "high"
    assert efforts_by_id["opencode-go-hy4-flash"]["efforts"] == ["none", "high"]
    assert efforts_by_id["opencode-go-hy4-flash"]["default_effort"] == "none"
    assert "prompts" not in default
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
    store.save_factory_settings("codex-luna", None)
    effective, state = store.get_agent_config()
    assert effective["writing_model"]["selected"] == "codex-luna"
    assert "prompts" not in effective and "prompts" not in state
    assert state["writing_model"]["state"] == "customized"
    assert "fallback" not in state and "fallback" not in effective
    store.reset_agent_config_section("writing_model")
    assert store.get_agent_config()[1]["writing_model"]["state"] == "following"


def test_legacy_values_equal_to_builtin_remain_following(tmp_path):
    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    store.save_factory_settings("antigravity-helium", None)
    _, states = store.get_agent_config()
    assert states["writing_model"]["state"] == "following"
    assert "prompts" not in states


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
    store.save_agent_config({"subagents": retired})
    assert "subagents" not in _stored_record(store).sections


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
    assert effective["writing_model"] == {"selected": "antigravity-helium", "effort": "low"}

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
    assert after["writing_model"] == {"selected": "antigravity-helium", "effort": "low"}
    assert statuses["writing_model"]["fallback"] == {
        "removed": "opencode-mimo-free", "to": "antigravity-helium", "reason": "removed_from_built_in_catalog",
    }
    assert _stored_record(store).sections["writing_model"].content["selected"] == "opencode-mimo-free"
    assert after["t3"]["default_thread_env_mode"] == "local"


def test_legacy_writing_model_saves_update_the_spec(tmp_path):
    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    store.get_agent_config()
    store.save_factory_settings("codex-luna", None)

    document, _ = store.get_agent_config()
    assert document["writing_model"]["selected"] == "codex-luna"
    assert "prompts" not in document
    assert "fallback" not in document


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


def test_schema_and_validate_routes_are_registry_derived(tmp_path, monkeypatch):
    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    monkeypatch.setattr(_routes, "_store", lambda: store)
    schema = {section["name"]: section for section in get_schema()["sections"]}
    assert list(schema) == list(load_default())
    assert schema["t3"]["description"] == "T3 thread defaults."
    assert set(schema["t3"]["schema"]["properties"]) == {"default_thread_env_mode", "auto_settle", "favorites"}
    assert "selected" in schema["writing_model"]["schema"]["properties"]
    assert "description" in schema["writing_model"]["schema"]["properties"]["selected"]
    # A full catalog validates only with the base its editor loaded, as a save requires (ADR 0235 decision 6).
    base = store.get_writing_base_hash()
    assert validate_agent_config(YamlDocument(yaml=yaml_text(load_default()), base_writing_hash=base)) == {"valid": True, "errors": []}


def test_invalid_multi_section_save_leaves_all_sections_unchanged(tmp_path):
    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    before, _ = store.get_agent_config()
    with pytest.raises(ValueError, match="writing_model.selected"):
        store.save_agent_config({
            "t3": {**load_default()["t3"], "default_thread_env_mode": "local"},
            "writing_model": {"selected": "missing-model"},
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
    assert "prompts" not in read_body["document"]
    assert "prompts" not in read_body["default_document"]
    assert "prompts:" not in read_body["default_yaml"]
    payload = {"sections": {
        "t3": {**read_body["document"]["t3"], "default_thread_env_mode": "local"},
        "writing_model": {"selected": "missing-model"},
    }}
    failed = client.put("/api/agent-config", json=payload)
    assert failed.status_code == 400
    assert failed.json()["detail"]["errors"][0]["section"] == "writing_model"
    current = client.get("/api/agent-config").json()["sections"]
    assert current["writing_model"]["state"] == "following"
    assert current["t3"]["state"] == "following"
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
    custom_t3 = {**default["t3"], "default_thread_env_mode": "local"}
    store.save_agent_config({"t3": custom_t3})
    before = _stored_record(store).sections["t3"]

    moved = {**default, "t3": {**default["t3"], "favorites": []}}
    monkeypatch.setattr(_state, "load_default", lambda: moved)
    assert store.get_agent_config()[1]["t3"]["default_changed"] is True

    # Saving another section must not clear the flag or rewrite the t3 record.
    document, _ = store.get_agent_config()
    assert "prompts" not in document
    store.save_agent_config({"writing_model": {"selected": "codex-luna"}})
    assert store.get_agent_config()[1]["t3"]["default_changed"] is True
    assert _stored_record(store).sections["t3"] == before

    # The legacy Settings route also leaves the t3 flag and record alone.
    store.save_factory_settings("codex-luna", None)
    assert store.get_agent_config()[1]["t3"]["default_changed"] is True
    assert _stored_record(store).sections["t3"] == before

    # Changing the section itself is a new save: it is stamped against the current default.
    store.save_agent_config({"t3": {**custom_t3, "favorites": []}})
    assert store.get_agent_config()[1]["t3"]["default_changed"] is False


def test_keep_section_route_clears_default_changed_and_preserves_custom_copy(tmp_path, monkeypatch):
    from sandbox.agent_config import _state

    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    monkeypatch.setattr(_routes, "_store", lambda: store)
    default = load_default()
    custom_t3 = {**default["t3"], "default_thread_env_mode": "local"}
    store.save_agent_config({"t3": custom_t3})

    moved = {**default, "t3": {**default["t3"], "favorites": []}}
    monkeypatch.setattr(_state, "load_default", lambda: moved)
    monkeypatch.setattr(_routes, "load_default", lambda: moved)

    app = FastAPI()
    app.include_router(_routes.router)
    client = TestClient(app)

    assert client.get("/api/agent-config").json()["sections"]["t3"]["default_changed"] is True
    kept = client.post("/api/agent-config/sections/t3/keep")
    assert kept.status_code == 200
    body = kept.json()
    assert body["sections"]["t3"] == {"state": "customized", "default_changed": False}
    assert body["document"]["t3"]["default_thread_env_mode"] == "local"
    assert client.post("/api/agent-config/sections/unknown/keep").status_code == 404


def test_t3_save_ignores_retired_keys_and_preserves_active_customization(tmp_path):
    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    default = load_default()
    content = {**default["t3"], "default_thread_env_mode": "local", "driver_order": ["codex"], "models": []}

    store.save_agent_config({"t3": content})

    effective, states = store.get_agent_config()
    assert effective["t3"] == {**default["t3"], "default_thread_env_mode": "local"}
    assert states["t3"] == {"state": "customized", "default_changed": False}
    stored = _stored_record(store).sections["t3"].content
    assert stored == {**default["t3"], "default_thread_env_mode": "local"}


def test_stored_t3_retired_keys_are_dropped_once_preserving_customization_and_drift(tmp_path):
    from sandbox.agent_config._models import AgentConfigRecord, CustomizedSection

    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    default = load_default()
    legacy_default = {
        **default["t3"],
        "driver_order": ["antigravity", "opencode", "claudeAgent", "codex"],
        "models": [],
    }
    custom_active = {
        **default["t3"],
        "default_thread_env_mode": "local",
        "auto_settle": {"inactive_days": 3, "on_merge": True, "keep_pull_requests": True},
        "favorites": [{"provider": "codex", "model": "gpt-6.1-sol"}],
    }
    legacy_content = {
        **custom_active,
        "driver_order": ["codex", "claudeAgent"],
        "models": [{
            "provider": "codex", "model": "gpt-6-luna", "label": "Codex · GPT-6 Luna",
            "option_key": "reasoningEffort", "options": ["low", "medium", "high", "xhigh", "max"],
            "default_option": "medium",
        }],
    }
    with store._tx() as conn:
        store._db_put_singleton(conn, "agent_config", AgentConfigRecord(
            migrated=True,
            opencode_model_added=True,
            sections={"t3": CustomizedSection(
                content=legacy_content, default_hash=section_hash(legacy_default), saved_at="2026-01-01T00:00:00Z",
            )},
        ))

    effective, states = store.get_agent_config()

    assert effective["t3"] == custom_active
    assert states["t3"] == {"state": "customized", "default_changed": True}
    first = _stored_record(store)
    assert first.opencode_model_added is True
    assert first.sections["t3"].content == custom_active
    assert first.sections["t3"].default_hash == section_hash(legacy_default)
    assert first.sections["t3"].saved_at == "2026-01-01T00:00:00Z"

    # A second read is idempotent.
    store.get_agent_config()
    assert _stored_record(store) == first

    # Saving keeps the inert legacy flag and parses the strict stored record cleanly.
    store.save_agent_config({"t3": custom_active})
    saved = _stored_record(store)
    assert saved.opencode_model_added is True
    assert saved.sections["t3"] == first.sections["t3"]


def test_stored_t3_with_only_retired_differences_returns_to_following_default(tmp_path):
    from sandbox.agent_config._models import AgentConfigRecord, CustomizedSection

    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    default = load_default()
    legacy_default = {**default["t3"], "driver_order": ["codex"], "models": []}
    with store._tx() as conn:
        store._db_put_singleton(conn, "agent_config", AgentConfigRecord(
            migrated=True,
            sections={"t3": CustomizedSection(
                content=legacy_default, default_hash=section_hash(legacy_default), saved_at="2026-01-01T00:00:00Z",
            )},
        ))

    effective, states = store.get_agent_config()

    assert effective["t3"] == default["t3"]
    assert states["t3"] == {"state": "following", "default_changed": False}
    assert "t3" not in _stored_record(store).sections
    store.get_agent_config()
    assert "t3" not in _stored_record(store).sections


@pytest.mark.parametrize(("saved", "effort", "expected_effort"), [
    ("antigravity-hydrogen", "high", "high"),           # saved Hydrogen keeps the saved effort
    ("antigravity-hydrogen-low", None, "low"),          # the retired -low id maps to Helium at low effort
])
def test_saved_hydrogen_writing_model_normalizes_to_helium(saved, effort, expected_effort):
    entries = [{"id": "antigravity-helium"}, {"id": "codex-luna"}]
    cfg = {"selected": saved, **({"effort": effort} if effort else {})}
    assert normalize_legacy_writing_model(cfg, entries) == {"selected": "antigravity-helium", "effort": expected_effort}


def test_helium_selection_is_not_rewritten():
    cfg = {"selected": "antigravity-helium", "effort": "low"}
    assert normalize_legacy_writing_model(cfg, [{"id": "antigravity-helium"}]) == cfg
