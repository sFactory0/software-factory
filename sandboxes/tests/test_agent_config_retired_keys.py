"""Retired Orchestration Spec sections are dropped once, never fail a read or a save, and are not imported (ADR 0239 decision 6)."""
import json

import pytest
from pydantic import BaseModel, ConfigDict

from sandbox.agent_config._core import load_default, validate_document
from sandbox.agent_config._models import AgentConfigRecord, CustomizedSection
from sandbox.apps._store import FactoryStateStore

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


def test_stored_fallback_and_prompts_sections_are_dropped_once(tmp_path):
    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    default = load_default()
    _seed(store, AgentConfigRecord(migrated=True, entry_deltas_migrated=True, sections={
        "fallback": CustomizedSection(content={"enabled": True, "rules": []}, default_hash="old", saved_at=STORED_AT),
        "prompts": CustomizedSection(
            content={"issue_improvement_prompt": "Retired prompt marker"},
            default_hash="old", saved_at=STORED_AT,
        ),
    }))

    effective, states = store.get_agent_config()
    assert "fallback" not in effective and "fallback" not in states
    assert "prompts" not in effective and "prompts" not in states
    assert effective == default
    assert _stored(store).sections == {}
    assert "Retired prompt marker" not in _stored(store).model_dump_json()

    again, _ = store.get_agent_config()
    assert again == effective
    assert _stored(store).sections == {}


def test_retired_sections_are_ignored_on_save(tmp_path):
    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    store.save_agent_config({"fallback": {"enabled": True, "rules": []}})
    store.save_agent_config({"prompts": {"issue_improvement_prompt": "Retired prompt"}})
    store.save_agent_config({**load_default(), "fallback": {"enabled": False, "rules": []}, "prompts": {}}, replace=True)
    stored = _stored(store).sections
    assert "fallback" not in stored and "prompts" not in stored


def test_validate_document_ignores_retired_sections():
    document = load_default()
    parsed = validate_document({
        **document,
        "fallback": {"enabled": False, "rules": []},
        "prompts": {"issue_improvement_prompt": "Retired prompt"},
    })
    assert "fallback" not in parsed and "prompts" not in parsed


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


def test_first_import_ignores_legacy_prompt_values_and_a_restart_removes_model_fallback_once(tmp_path):
    path = tmp_path / "factory.db"
    store = FactoryStateStore(db_path=path)
    with store._tx() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO singletons (name, updated_at, data_json) VALUES (?, ?, ?)",
            ("factory_settings", STORED_AT, json.dumps({
                "writing_model": "codex-luna",
                "default_repository": None,
                "default_repository_set": True,
                "issue_improvement_prompt": "imported prompt",
                "work_on_issues_template": "legacy template {{issues}}",
            })),
        )
        store._db_put_singleton(conn, "model_fallback", LegacyModelFallbackRow(enabled=True))

    restarted = FactoryStateStore(db_path=path)  # a backend start removes the inert singleton (ADR 0239 decision 6)
    with restarted._tx(read_only=True) as conn:
        assert restarted._db_get_singleton(conn, "model_fallback", LegacyModelFallbackRow) is None

    effective, _ = restarted.get_agent_config()
    assert effective["writing_model"]["selected"] == "codex-luna"
    assert "prompts" not in effective and "fallback" not in effective
    assert set(_stored(restarted).sections) == {"writing_model"}
    assert "imported prompt" not in _stored(restarted).model_dump_json()

    rows = _singleton_rows(restarted)
    FactoryStateStore(db_path=path)  # the next start finds nothing to remove and changes nothing
    assert _singleton_rows(restarted) == rows
