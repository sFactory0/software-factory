"""Orchestration Spec section of a Settings Export: content changes, and what an older file may touch."""

from sandbox.agent_config._core import load_default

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
