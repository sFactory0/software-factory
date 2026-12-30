"""Orchestration Spec section of a Settings Export: content changes, and what an older file may touch."""

import pytest

from sandbox.agent_config._core import load_default
from sandbox.settings_transfer import InvalidFile

pytestmark = pytest.mark.slow_sandbox

ORCHESTRATION = "orchestration_spec"
KIND = "software-factory-settings-export"


def _file(selected: str) -> dict:
    names = list(load_default())
    return {"kind": KIND, "schema_version": 2, "sections": {ORCHESTRATION: {
        "customized": {"writing_model": {"selected": selected}},
        "following": [name for name in names if name != "writing_model"],
    }}}


def _section(result, name):
    return next(item for item in result["sections"] if item["id"] == name)


def test_different_content_for_an_already_customized_section_is_previewed_and_applied(target, make_transfer):
    make_transfer(target).apply(_file("codex-luna"), [ORCHESTRATION])
    assert target.get_agent_config()[0]["writing_model"]["selected"] == "codex-luna"

    incoming = _file("claude-haiku")
    plan = _section(make_transfer(target).preview(incoming), ORCHESTRATION)
    changes = {field["key"]: field["change"] for field in plan["fields"]}
    # Both sides are "customized", so only the content can show that this section changes.
    assert plan["status"] == "changed"
    assert changes["writing_model"] == "changed"

    make_transfer(target).apply(incoming, [ORCHESTRATION])
    assert target.get_agent_config()[0]["writing_model"]["selected"] == "claude-haiku"
    assert _section(make_transfer(target).preview(incoming), ORCHESTRATION)["status"] == "unchanged"


def test_a_version_2_file_with_the_retired_subagents_section_is_migrated(target, make_transfer):
    names = list(load_default())
    legacy = {"kind": KIND, "schema_version": 2, "sections": {ORCHESTRATION: {
        "customized": {
            "subagents": {"roles": {}, "force_subagent_model": "claude-haiku-5-5"},
            "writing_model": {"selected": "codex-luna"},
        },
        "following": [name for name in names if name not in {"subagents", "writing_model"}],
    }}}

    result = make_transfer(target).apply(legacy, [ORCHESTRATION])

    assert result["sections"][0]["outcome"] == "applied"
    effective = target.get_agent_config()[0]
    assert "subagents" not in effective
    assert effective["writing_model"]["selected"] == "codex-luna"


def test_an_older_file_without_the_moved_sections_gains_no_spec_or_factory_section(target, make_transfer):
    # Importing a trimmed version 1 file must not reset every section to its default.
    older = {"kind": KIND, "schema_version": 1, "sections": {"host_settings": {"git_name": "Ada"}}}
    result = make_transfer(target).preview(older)
    assert [item["id"] for item in result["sections"]] == ["host_settings"]


# --- Version 4: the stored models.writing delta travels as a delta (ADR 0235 decision 7) -----------------------

ALL_SECTIONS = ("t3", "writing_model", "opencode")


def _delta_writing() -> list:
    """The built-in catalog with one hidden entry, one override and one addition."""
    writing = [row for row in load_default()["models"]["writing"] if row["id"] != "opencode-go-deepseek"]
    writing = [{**row, "label": "Mine"} if row["id"] == "claude-haiku" else row for row in writing]
    return [*writing, {**writing[0], "id": "custom", "model": "custom-model"}]


def test_a_version_6_export_carries_only_the_delta_and_round_trips_exactly(store, target, make_transfer):
    store.save_agent_config({"models": {"writing": _delta_writing()}})

    exported = make_transfer(store).export()
    spec = exported["sections"][ORCHESTRATION]

    assert exported["schema_version"] == 6
    assert spec["writing_delta"]["hidden"] == ["opencode-go-deepseek"]
    assert [row["id"] for row in spec["writing_delta"]["overrides"]] == ["claude-haiku"]
    assert [row["id"] for row in spec["writing_delta"]["additions"]] == ["custom"]
    assert "models" not in spec["customized"] and "models" not in spec["following"]
    assert "builder" not in str(exported) and "prompts" not in str(exported)

    result = make_transfer(target).apply(exported, [ORCHESTRATION])

    assert _section(result, ORCHESTRATION)["outcome"] == "applied"
    assert target.get_agent_config()[0]["models"] == store.get_agent_config()[0]["models"]
    assert make_transfer(target).export()["sections"][ORCHESTRATION] == spec
    assert _section(make_transfer(target).preview(exported), ORCHESTRATION)["status"] == "unchanged"


def test_a_current_export_applies_the_delta_without_hiding_anything_else(store, target, make_transfer):
    store.save_agent_config({"models": {"writing": _delta_writing()}})
    exported = make_transfer(store).export()

    make_transfer(target).apply(exported, [ORCHESTRATION])

    ids = [row["id"] for row in target.get_agent_config()[0]["models"]["writing"]]
    assert ids == ["antigravity-helium", "codex-luna", "claude-haiku", "opencode-go-hy4-flash", "custom"]


def test_a_version_4_import_drops_builder_catalog_and_models_bookkeeping(target, make_transfer):
    builder = [{"provider": "codex", "model": "gpt-5.4", "label": "Codex · Default"}]
    spec = {
        "customized": {"models": {"builder": builder}},
        "following": list(ALL_SECTIONS),
        "writing_delta": {"overrides": [], "additions": [], "hidden": ["codex-luna"]},
    }
    file = {"kind": KIND, "schema_version": 4, "sections": {ORCHESTRATION: spec}}

    result = make_transfer(target).apply(file, [ORCHESTRATION])

    assert _section(result, ORCHESTRATION)["outcome"] == "applied"
    effective_models = target.get_agent_config()[0]["models"]
    assert set(effective_models) == {"writing"}
    assert "codex-luna" not in [row["id"] for row in effective_models["writing"]]
    exported_spec = make_transfer(target).export()["sections"][ORCHESTRATION]
    assert "models" not in exported_spec["customized"] and "models" not in exported_spec["following"]
    assert "builder" not in str(exported_spec)


def test_a_version_4_following_models_section_drops_bookkeeping(target, make_transfer):
    spec = {
        "customized": {},
        "following": ["t3", "models", "writing_model", "prompts", "opencode"],
        "writing_delta": {"overrides": [], "additions": [], "hidden": []},
    }
    file = {"kind": KIND, "schema_version": 4, "sections": {ORCHESTRATION: spec}}

    plan = _section(make_transfer(target).preview(file), ORCHESTRATION)
    result = _section(make_transfer(target).apply(file, [ORCHESTRATION]), ORCHESTRATION)

    assert plan["status"] == "unchanged"
    assert result["outcome"] == "unchanged"
    assert target.get_agent_config()[0]["models"] == {"writing": load_default()["models"]["writing"]}


@pytest.mark.parametrize("delta", [
    {"overrides": [], "additions": [], "hidden": [], "order": []},
    {"overrides": [], "additions": []},
])
def test_a_writing_delta_with_unknown_or_missing_keys_is_refused(target, make_transfer, delta):
    spec = {"customized": {}, "following": list(ALL_SECTIONS), "writing_delta": delta}
    file = {"kind": KIND, "schema_version": 5, "sections": {ORCHESTRATION: spec}}
    with pytest.raises(InvalidFile):
        make_transfer(target).preview(file)


def test_a_version_4_following_models_section_cannot_carry_a_writing_delta(target, make_transfer):
    spec = {"customized": {}, "following": ["t3", "models", *ALL_SECTIONS[1:]], "writing_delta": {
        "overrides": [], "additions": [], "hidden": ["codex-luna"],
    }}
    file = {"kind": KIND, "schema_version": 4, "sections": {ORCHESTRATION: spec}}
    with pytest.raises(InvalidFile):
        make_transfer(target).preview(file)


# --- A saved Writing Model that a catalog edit removes: the export keeps the saved choice (ADR 0235 decision 5) ----

def _without(writing_id: str) -> list:
    return [row for row in load_default()["models"]["writing"] if row["id"] != writing_id]


def _save_then_remove_selection(store) -> None:
    """Save codex-luna at high effort, then drop its entry from the catalog: the effective selection falls back."""
    store.save_agent_config({"writing_model": {"selected": "codex-luna", "effort": "high"}})
    store.save_agent_config({"models": {"writing": _without("codex-luna")}})
    assert store.get_agent_config()[1]["writing_model"]["fallback"]["removed"] == "codex-luna"
    assert store.get_agent_config()[0]["writing_model"]["selected"] == "antigravity-helium"


def test_export_writes_the_saved_writing_model_when_a_catalog_edit_falls_it_back(store, make_transfer):
    _save_then_remove_selection(store)

    spec = make_transfer(store).export()["sections"][ORCHESTRATION]

    assert spec["customized"]["writing_model"] == {"selected": "codex-luna", "effort": "high"}
    assert "writing_model" not in spec["following"]


def test_a_re_import_of_a_fallen_back_export_keeps_the_saved_writing_model(store, make_transfer):
    _save_then_remove_selection(store)
    exported = make_transfer(store).export()

    result = make_transfer(store).apply(exported, [ORCHESTRATION])

    # The saved selection that still names the removed entry is not a skip (ADR 0235 decision 6).
    assert _section(result, ORCHESTRATION)["skipped"] == []
    assert store.get_saved_writing_model() == {"selected": "codex-luna", "effort": "high"}
    assert store.get_agent_config()[1]["writing_model"]["fallback"]["removed"] == "codex-luna"


def test_an_import_naming_an_unknown_writing_model_other_than_the_saved_one_is_still_skipped(store, make_transfer):
    _save_then_remove_selection(store)
    exported = make_transfer(store).export()
    exported["sections"][ORCHESTRATION]["customized"]["writing_model"] = {"selected": "unknown-model", "effort": "high"}

    result = make_transfer(store).apply(exported, [ORCHESTRATION])

    assert _section(result, ORCHESTRATION)["skipped"] == [
        {"field": "Writing Model", "reason": "The selected Writing Model is not in the catalog."},
    ]
    assert store.get_saved_writing_model() == {"selected": "codex-luna", "effort": "high"}
    assert store.get_agent_config()[0]["writing_model"]["selected"] == "antigravity-helium"


def test_export_of_a_saved_writing_model_that_still_resolves_is_unchanged(store, make_transfer):
    store.save_agent_config({"writing_model": {"selected": "codex-luna", "effort": "high"}})

    spec = make_transfer(store).export()["sections"][ORCHESTRATION]

    assert spec["customized"]["writing_model"] == {"selected": "codex-luna", "effort": "high"}
    assert store.get_agent_config()[1]["writing_model"]["fallback"] is None


def test_a_re_import_that_changes_another_section_keeps_the_saved_writing_model(store, make_transfer):
    _save_then_remove_selection(store)
    exported = make_transfer(store).export()
    spec = exported["sections"][ORCHESTRATION]
    spec["customized"]["t3"] = {**load_default()["t3"], "default_thread_env_mode": "local"}
    spec["following"] = [name for name in spec["following"] if name != "t3"]

    result = make_transfer(store).apply(exported, [ORCHESTRATION])

    assert _section(result, ORCHESTRATION)["outcome"] == "applied"
    assert store.get_agent_config()[0]["t3"]["default_thread_env_mode"] == "local"
    assert store.get_saved_writing_model() == {"selected": "codex-luna", "effort": "high"}
    assert store.get_agent_config()[1]["writing_model"]["fallback"]["removed"] == "codex-luna"
