"""Per-entry merge of models.writing, the Writing Model fallback and the one-time migration (ADR 0235)."""

import copy

import pytest

from sandbox.agent_config import _state
from sandbox.agent_config._core import load_default, merge_writing, resolve_writing_entry, writing_delta_from
from sandbox.agent_config._models import AgentConfigRecord, CustomizedSection
from sandbox.apps._store import FactoryStateStore

pytestmark = pytest.mark.slow_sandbox

FALLBACK = {
    "removed": "opencode-go-deepseek",
    "to": "antigravity-helium",
    "reason": "removed_from_built_in_catalog",
}


def _entry(entry_id: str, **changes):
    base = next(row for row in load_default()["models"]["writing"] if row["id"] == entry_id)
    return {**base, **changes}


def _without(entry_id: str):
    return [row for row in load_default()["models"]["writing"] if row["id"] != entry_id]


def _upgrade(monkeypatch, change):
    """Simulate a deploy whose Built-in Default changed, without touching the repository file."""
    changed = copy.deepcopy(load_default())
    change(changed)
    monkeypatch.setattr(_state, "load_default", lambda: changed)
    return changed


def _stored(store) -> AgentConfigRecord:
    with store._tx(read_only=True) as conn:
        return store._db_get_singleton(conn, "agent_config", AgentConfigRecord)


def _save_writing(store, writing: list) -> None:
    builder = load_default()["models"]["builder"]
    store.save_agent_config({"models": {"builder": builder, "writing": writing}})


def test_merge_applies_overrides_then_additions_then_hides():
    default = load_default()["models"]["writing"]
    delta = {
        "overrides": [_entry("claude-haiku", label="Mine")],
        "additions": [{**_entry("codex-luna"), "id": "custom", "model": "custom-model"}],
        "hidden": ["opencode-go-deepseek"],
    }

    merged = merge_writing(default, delta)

    assert [row["id"] for row in merged] == ["antigravity-helium", "codex-luna", "claude-haiku", "custom"]
    assert merged[2]["label"] == "Mine"


def test_an_override_stays_pinned_when_its_built_in_entry_is_removed():
    default = [row for row in load_default()["models"]["writing"] if row["id"] != "codex-luna"]

    merged = merge_writing(default, {"overrides": [_entry("codex-luna", label="Pinned")]})

    assert merged[-1]["id"] == "codex-luna"
    assert merged[-1]["label"] == "Pinned"


def test_a_stored_delta_round_trips_through_the_merged_catalog():
    default = load_default()["models"]["writing"]
    delta = {
        "overrides": [_entry("claude-haiku", label="Mine")],
        "additions": [{**_entry("codex-luna"), "id": "custom"}],
        "hidden": ["opencode-go-deepseek"],
    }

    assert writing_delta_from(merge_writing(default, delta), default) == delta


def test_built_in_additions_and_removals_reach_a_customized_catalog(tmp_path, monkeypatch):
    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    _save_writing(store, [
        _entry("antigravity-helium"),
        _entry("claude-haiku", label="Mine"),
        _entry("opencode-go-deepseek"),
        {**_entry("codex-luna"), "id": "custom", "model": "custom-model"},
    ])
    # codex-luna was hidden by the save above (absent from the list), so a later default keeps it hidden.
    _upgrade(monkeypatch, lambda d: d["models"].__setitem__(
        "writing", [*_without("opencode-go-deepseek"), {**_entry("codex-luna"), "id": "codex-next", "model": "gpt-next"}]
    ))

    effective, statuses = store.get_agent_config()

    assert [row["id"] for row in effective["models"]["writing"]] == [
        "antigravity-helium", "claude-haiku", "codex-next", "custom",
    ]
    assert effective["models"]["writing"][1]["label"] == "Mine"
    assert statuses["models"]["state"] == "customized"
    assert statuses["models"]["default_changed"] is False


def test_removed_selected_writing_model_falls_back_with_a_notice_and_keeps_the_saved_section(tmp_path, monkeypatch):
    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    store.save_agent_config({"writing_model": {"selected": "opencode-go-deepseek", "effort": "high"}})
    _upgrade(monkeypatch, lambda d: d["models"].__setitem__("writing", _without("opencode-go-deepseek")))

    effective, statuses = store.get_agent_config()

    assert effective["writing_model"] == {"selected": "antigravity-helium", "effort": "low"}
    assert statuses["writing_model"]["fallback"] == FALLBACK
    # The fallback is resolution only: the compiled entry is the Built-in Default, not another provider's model.
    assert resolve_writing_entry(effective)["id"] == "antigravity-helium"
    assert _stored(store).sections["writing_model"].content == {"selected": "opencode-go-deepseek", "effort": "high"}


def test_the_next_writing_model_save_records_the_choice(tmp_path, monkeypatch):
    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    store.save_agent_config({"writing_model": {"selected": "opencode-go-deepseek", "effort": "high"}})
    _upgrade(monkeypatch, lambda d: d["models"].__setitem__("writing", _without("opencode-go-deepseek")))

    after, statuses = store.save_agent_config({"writing_model": {"selected": "codex-luna", "effort": "medium"}})

    assert statuses["writing_model"]["fallback"] is None
    assert after["writing_model"]["selected"] == "codex-luna"
    assert _stored(store).sections["writing_model"].content["selected"] == "codex-luna"


def test_settings_view_reports_the_fallback_notice(tmp_path, monkeypatch):
    from sandbox.writing_model._routes import _view

    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    store.save_agent_config({"writing_model": {"selected": "opencode-go-deepseek", "effort": "high"}})
    _upgrade(monkeypatch, lambda d: d["models"].__setitem__("writing", _without("opencode-go-deepseek")))

    view = _view(store)

    assert view["writing_model"] == "antigravity-helium"
    assert view["writing_model_fallback"] == FALLBACK


def test_the_built_in_default_writing_model_cannot_be_hidden(tmp_path):
    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    with pytest.raises(ValueError, match="cannot be removed"):
        _save_writing(store, _without("antigravity-helium"))


def test_an_unknown_selection_is_refused_but_a_saved_one_survives_a_raw_replace(tmp_path, monkeypatch):
    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    store.save_agent_config({"writing_model": {"selected": "opencode-go-deepseek", "effort": "high"}})
    upgraded = _upgrade(monkeypatch, lambda d: d["models"].__setitem__("writing", _without("opencode-go-deepseek")))

    with pytest.raises(ValueError, match="writing_model.selected"):
        store.save_agent_config({"writing_model": {"selected": "retired-model"}})
    with pytest.raises(ValueError, match="writing_model.selected"):
        store.save_agent_config({**upgraded, "writing_model": {"selected": "retired-model"}}, replace=True)

    # A raw document that repeats the saved selection is accepted; the effective selection falls back.
    effective, statuses = store.save_agent_config(
        {**upgraded, "writing_model": {"selected": "opencode-go-deepseek", "effort": "high"}}, replace=True
    )
    assert effective["writing_model"]["selected"] == "antigravity-helium"
    assert statuses["writing_model"]["fallback"] == FALLBACK


def _models_save(writing: list) -> dict:
    """The payload the Orchestration models save sends: a partial save that carries only the models section."""
    return {"models": {"builder": load_default()["models"]["builder"], "writing": writing}}


def test_a_partial_models_save_removing_the_saved_writing_model_falls_back_with_a_notice(tmp_path):
    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    store.save_agent_config({"writing_model": {"selected": "opencode-go-deepseek", "effort": "high"}})
    saved_before = _stored(store).sections["writing_model"]

    effective, statuses = store.save_agent_config(_models_save(_without("opencode-go-deepseek")))

    assert _stored(store).writing_delta.hidden == ["opencode-go-deepseek"]
    assert statuses["writing_model"]["fallback"] == FALLBACK
    assert effective["writing_model"] == {"selected": "antigravity-helium", "effort": "low"}
    # The Factory Settings view carries the same notice (ADR 0235 decision 5).
    from sandbox.writing_model._routes import _view

    assert _view(store)["writing_model_fallback"] == FALLBACK
    # The saved writing_model section is not rewritten, only the effective resolution falls back.
    assert _stored(store).sections["writing_model"] == saved_before
    # No runtime provider or model fallback (ADR 0115 decision 1): the compiled entry is the Built-in Default.
    assert resolve_writing_entry(effective) == resolve_writing_entry(load_default())


def test_a_later_partial_models_save_keeps_the_fallback_active(tmp_path):
    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    store.save_agent_config({"writing_model": {"selected": "opencode-go-deepseek", "effort": "high"}})
    store.save_agent_config(_models_save(_without("opencode-go-deepseek")))

    effective, statuses = store.save_agent_config(
        _models_save([*_without("opencode-go-deepseek"), {**_entry("codex-luna"), "id": "custom"}])
    )

    assert statuses["writing_model"]["fallback"] == FALLBACK
    assert effective["writing_model"]["selected"] == "antigravity-helium"
    assert _stored(store).sections["writing_model"].content == {"selected": "opencode-go-deepseek", "effort": "high"}


def test_a_partial_save_still_refuses_an_explicit_unknown_selection(tmp_path):
    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    store.save_agent_config({"writing_model": {"selected": "opencode-go-deepseek", "effort": "high"}})

    # A partial models save may carry the saved selection forward, but an explicit unknown selection is refused.
    with pytest.raises(ValueError, match="writing_model.selected"):
        store.save_agent_config({
            **_models_save(_without("opencode-go-deepseek")),
            "writing_model": {"selected": "retired-model"},
        })
    with pytest.raises(ValueError, match="writing_model.selected"):
        store.save_agent_config({"writing_model": {"selected": "retired-model"}})

    # A refused save leaves the catalog and the saved selection exactly as they were.
    assert _stored(store).writing_delta.hidden == []
    assert _stored(store).sections["writing_model"].content == {"selected": "opencode-go-deepseek", "effort": "high"}


def test_a_stored_full_catalog_migrates_once_into_a_delta(tmp_path):
    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    default = load_default()
    builder = [{**default["models"]["builder"][0], "label": "Old builder"}, *default["models"]["builder"][1:]]
    full_copy = [
        _entry("antigravity-helium"),
        _entry("claude-haiku", label="Mine"),
        {**_entry("codex-luna"), "id": "custom", "model": "custom-model"},
    ]
    with store._tx() as conn:
        store._db_put_singleton(conn, "agent_config", AgentConfigRecord(migrated=True, sections={
            "models": CustomizedSection(
                content={"builder": builder, "writing": full_copy},
                default_hash="old",
                saved_at="2026-01-01T00:00:00Z",
            ),
        }))

    effective, _ = store.get_agent_config()

    # Built-in IDs missing from the stored copy follow the default, so codex-luna and opencode-go-deepseek appear.
    assert [row["id"] for row in effective["models"]["writing"]] == [
        "antigravity-helium", "codex-luna", "claude-haiku", "opencode-go-deepseek", "custom",
    ]
    stored = _stored(store)
    assert stored.entry_deltas_migrated is True
    assert [row.id for row in stored.writing_delta.overrides] == ["claude-haiku"]
    assert [row.id for row in stored.writing_delta.additions] == ["custom"]
    assert stored.writing_delta.hidden == []
    assert set(stored.sections) == {"models"}
    assert stored.sections["models"].content == {"builder": builder}
    assert store.get_agent_config()[0]["models"] == effective["models"]


def test_reset_clears_every_writing_delta(tmp_path):
    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    _save_writing(store, [*_without("opencode-go-deepseek"), {**_entry("codex-luna"), "id": "custom"}])
    assert store.get_agent_config()[1]["models"]["state"] == "customized"

    assert store.reset_agent_config_section("models") is True

    effective, statuses = store.get_agent_config()
    assert effective["models"]["writing"] == load_default()["models"]["writing"]
    assert statuses["models"]["state"] == "following"


def test_a_pinned_override_stays_an_override_across_a_full_save(tmp_path, monkeypatch):
    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    _save_writing(store, [_entry("codex-luna", label="Pinned") if row["id"] == "codex-luna" else row
                          for row in load_default()["models"]["writing"]])
    _upgrade(monkeypatch, lambda changed: changed["models"].update(
        writing=[row for row in changed["models"]["writing"] if row["id"] != "codex-luna"]))
    effective, _ = store.get_agent_config()
    assert effective["models"]["writing"][-1]["id"] == "codex-luna"

    store.save_agent_config({"models": effective["models"]})

    stored = _stored(store)
    assert [row.id for row in stored.writing_delta.overrides] == ["codex-luna"]
    assert stored.writing_delta.additions == []
    assert store.get_agent_config()[0]["models"] == effective["models"]
