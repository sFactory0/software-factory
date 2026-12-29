"""Retired Orchestration Spec keys are dropped once, never fail a read or a save, and are not imported (ADR 0239 decision 6)."""
import pytest
from pydantic import BaseModel, ConfigDict

from sandbox.agent_config._core import load_default, section_hash, validate_document
from sandbox.agent_config._models import AgentConfigRecord, CustomizedSection
from sandbox.apps._store import FactoryStateStore
from sandbox.writing_model._settings import FactorySettings

pytestmark = pytest.mark.slow_sandbox

STORED_AT = "2026-01-01T00:00:00Z"


class LegacyModelFallbackRow(BaseModel):
    """The shape of the inert model_fallback singleton row; declared here so this test outlives its package."""

    model_config = ConfigDict(extra="forbid")
    enabled: bool = False
    rules: list = []


def _stored(store):
    with store._tx(read_only=True) as conn:
        return store._db_get_singleton(conn, "agent_config", AgentConfigRecord)


def _seed(store, record):
    with store._tx() as conn:
        store._db_put_singleton(conn, "agent_config", record)


def test_stored_fallback_section_and_work_on_issues_template_are_dropped_once(tmp_path):
    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    default = load_default()
    legacy_prompts = {**default["prompts"], "work_on_issues_template": "legacy template {{issues}}"}
    _seed(store, AgentConfigRecord(migrated=True, entry_deltas_migrated=True, sections={
        "fallback": CustomizedSection(content={"enabled": True, "rules": []}, default_hash="old", saved_at=STORED_AT),
        "prompts": CustomizedSection(
            content=legacy_prompts, default_hash=section_hash(default["prompts"]), saved_at=STORED_AT,
        ),
    }))

    effective, states = store.get_agent_config()
    assert "fallback" not in effective and "fallback" not in states
    assert effective["prompts"] == default["prompts"]
    assert states["prompts"] == {"state": "following", "default_changed": False}
    assert _stored(store).sections == {}

    again, _ = store.get_agent_config()
    assert again == effective
    assert _stored(store).sections == {}


def test_a_customized_prompt_keeps_its_recorded_hash_when_only_the_retired_key_is_dropped(tmp_path):
    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    content = {**load_default()["prompts"], "issue_improvement_prompt": "custom prompt", "work_on_issues_template": "old"}
    _seed(store, AgentConfigRecord(migrated=True, entry_deltas_migrated=True, sections={
        "prompts": CustomizedSection(content=content, default_hash="recorded-hash", saved_at=STORED_AT),
    }))

    effective, states = store.get_agent_config()
    assert effective["prompts"] == {"issue_improvement_prompt": "custom prompt"}
    assert states["prompts"]["state"] == "customized"
    record = _stored(store).sections["prompts"]
    assert record.content == {"issue_improvement_prompt": "custom prompt"}
    assert (record.default_hash, record.saved_at) == ("recorded-hash", STORED_AT)

    store.get_agent_config()
    assert _stored(store).sections["prompts"] == record


def test_retired_sections_and_keys_are_ignored_on_save(tmp_path):
    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    store.save_agent_config({"fallback": {"enabled": True, "rules": []}})
    store.save_agent_config({"prompts": {"issue_improvement_prompt": "x", "work_on_issues_template": "y"}})
    store.save_agent_config({**load_default(), "fallback": {"enabled": False, "rules": []}}, replace=True)
    stored = _stored(store).sections
    assert "fallback" not in stored
    prompts = stored.get("prompts")
    assert prompts is None or "work_on_issues_template" not in prompts.content


def test_validate_document_ignores_retired_sections_and_keys():
    document = load_default()
    prompts = {**document["prompts"], "work_on_issues_template": "retired"}
    parsed = validate_document({**document, "fallback": {"enabled": False, "rules": []}, "prompts": prompts})
    assert "fallback" not in parsed
    assert "work_on_issues_template" not in parsed["prompts"]


def test_validate_and_save_ignore_the_retired_models_builder_catalog(tmp_path):
    document = load_default()
    seeded = {**document, "models": {"builder": [{"provider": "codex", "model": "old"}], "writing": document["models"]["writing"]}}
    parsed = validate_document(seeded)
    assert parsed["models"] == {"writing": document["models"]["writing"]}

    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    store.save_agent_config(seeded, replace=True)
    assert store.get_agent_config()[0]["models"] == parsed["models"]
    assert "models" not in _stored(store).sections


def _singleton_rows(store):
    with store._tx(read_only=True) as conn:
        return [tuple(row) for row in conn.execute("SELECT name, updated_at, data_json FROM singletons ORDER BY name")]


def test_the_first_import_ignores_the_retired_template_and_a_restart_removes_model_fallback_once(tmp_path):
    path = tmp_path / "factory.db"
    store = FactoryStateStore(db_path=path)
    with store._tx() as conn:
        store._db_put_singleton(conn, "factory_settings", FactorySettings(
            issue_improvement_prompt="imported prompt", work_on_issues_template="legacy template {{issues}}",
        ))
        store._db_put_singleton(conn, "model_fallback", LegacyModelFallbackRow(enabled=True))

    restarted = FactoryStateStore(db_path=path)  # a backend start removes the inert singleton (ADR 0239 decision 6)
    with restarted._tx(read_only=True) as conn:
        assert restarted._db_get_singleton(conn, "model_fallback", LegacyModelFallbackRow) is None

    effective, _ = restarted.get_agent_config()
    assert effective["prompts"] == {"issue_improvement_prompt": "imported prompt"}
    assert "fallback" not in effective
    assert set(_stored(restarted).sections) == {"prompts"}

    rows = _singleton_rows(restarted)
    FactoryStateStore(db_path=path)  # the next start finds nothing to remove and changes nothing
    assert _singleton_rows(restarted) == rows
