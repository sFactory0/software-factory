"""Settings Export schema 6 drops retired Prompts material from every older schema without failing."""

import pytest

from sandbox.agent_config._core import load_default
from sandbox.settings_transfer import InvalidFile
from st_support import catalog, document

pytestmark = pytest.mark.slow_sandbox

ORCHESTRATION = "orchestration_spec"
KIND = "software-factory-settings-export"
MARKER = "Retired editorial prompt marker"
TEMPLATE_MARKER = "Retired {{issues}} template marker"
EMPTY_DELTA = {"overrides": [], "additions": [], "hidden": []}


def _section(result, name):
    return next(item for item in result["sections"] if item["id"] == name)


def _assert_no_prompts(exported):
    spec = exported["sections"][ORCHESTRATION]
    assert "prompts" not in spec["customized"] and "prompts" not in spec["following"]
    assert MARKER not in str(exported) and TEMPLATE_MARKER not in str(exported)


@pytest.mark.parametrize("prompt_value", [MARKER, None])
def test_schema_1_prompt_values_are_ignored_and_dropped_without_failing(target, make_transfer, prompt_value):
    catalog(target, "acme/app")
    legacy = document(factory_settings={
        "writing_model": "codex-luna",
        "issue_improvement_prompt": prompt_value,
        "work_on_issues_template": TEMPLATE_MARKER,
        "default_repository": "acme/app",
    })

    result = make_transfer(target).apply(legacy, [ORCHESTRATION, "factory_settings"])

    assert all(item["skipped"] == [] for item in result["sections"])
    assert all(item["outcome"] in {"applied", "unchanged"} for item in result["sections"])
    effective = target.get_agent_config()[0]
    assert effective["writing_model"]["selected"] == "codex-luna"
    assert "prompts" not in effective
    exported = make_transfer(target).export()
    assert exported["schema_version"] == 6
    _assert_no_prompts(exported)


def test_schema_2_prompts_section_is_dropped_by_migration(target, make_transfer):
    legacy = {"kind": KIND, "schema_version": 2, "sections": {ORCHESTRATION: {
        "customized": {
            "writing_model": {"selected": "codex-luna"},
            "prompts": {"issue_improvement_prompt": MARKER},
        },
        "following": ["t3", "models", "opencode"],
    }}}

    result = make_transfer(target).apply(legacy, [ORCHESTRATION])

    assert _section(result, ORCHESTRATION)["outcome"] == "applied"
    assert _section(result, ORCHESTRATION)["skipped"] == []
    effective = target.get_agent_config()[0]
    assert effective["writing_model"]["selected"] == "codex-luna"
    assert "prompts" not in effective
    _assert_no_prompts(make_transfer(target).export())


def test_schema_3_prompts_section_is_dropped_with_models_migration(target, make_transfer):
    legacy = {"kind": KIND, "schema_version": 3, "sections": {ORCHESTRATION: {
        "customized": {
            "writing_model": {"selected": "codex-luna"},
            "prompts": {"issue_improvement_prompt": MARKER},
            "models": {"writing": load_default()["models"]["writing"]},
        },
        "following": ["t3", "opencode"],
    }}}

    result = make_transfer(target).apply(legacy, [ORCHESTRATION])

    assert _section(result, ORCHESTRATION)["outcome"] == "applied"
    assert _section(result, ORCHESTRATION)["skipped"] == []
    assert target.get_agent_config()[0]["writing_model"]["selected"] == "codex-luna"
    _assert_no_prompts(make_transfer(target).export())


def test_schema_4_prompts_section_is_dropped(target, make_transfer):
    legacy = {"kind": KIND, "schema_version": 4, "sections": {ORCHESTRATION: {
        "customized": {
            "writing_model": {"selected": "codex-luna"},
            "prompts": {"issue_improvement_prompt": MARKER},
        },
        "following": ["t3", "opencode"],
        "writing_delta": dict(EMPTY_DELTA),
    }}}

    result = make_transfer(target).apply(legacy, [ORCHESTRATION])

    assert _section(result, ORCHESTRATION)["outcome"] == "applied"
    assert _section(result, ORCHESTRATION)["skipped"] == []
    _assert_no_prompts(make_transfer(target).export())


def test_schema_5_prompts_section_is_dropped_and_other_content_survives(target, make_transfer):
    legacy = {"kind": KIND, "schema_version": 5, "sections": {ORCHESTRATION: {
        "customized": {
            "writing_model": {"selected": "codex-luna"},
            "prompts": {"issue_improvement_prompt": MARKER},
        },
        "following": ["t3", "opencode"],
        "writing_delta": {"overrides": [], "additions": [], "hidden": ["claude-haiku"]},
    }}}

    result = make_transfer(target).apply(legacy, [ORCHESTRATION])

    assert _section(result, ORCHESTRATION)["outcome"] == "applied"
    assert target.get_agent_config()[0]["writing_model"]["selected"] == "codex-luna"
    assert "claude-haiku" not in [row["id"] for row in target.get_agent_config()[0]["models"]["writing"]]
    exported = make_transfer(target).export()
    _assert_no_prompts(exported)
    assert exported["sections"][ORCHESTRATION]["writing_delta"]["hidden"] == ["claude-haiku"]


def test_schema_5_prompts_in_following_is_dropped(target, make_transfer):
    legacy = {"kind": KIND, "schema_version": 5, "sections": {ORCHESTRATION: {
        "customized": {},
        "following": ["t3", "writing_model", "prompts", "opencode"],
        "writing_delta": dict(EMPTY_DELTA),
    }}}

    plan = _section(make_transfer(target).preview(legacy), ORCHESTRATION)
    result = _section(make_transfer(target).apply(legacy, [ORCHESTRATION]), ORCHESTRATION)

    assert plan["status"] == "unchanged" and plan["skipped"] == []
    assert result["outcome"] == "unchanged"
    _assert_no_prompts(make_transfer(target).export())


def test_a_current_schema_6_file_carrying_prompts_is_ignored(target, make_transfer):
    file = {"kind": KIND, "schema_version": 6, "sections": {ORCHESTRATION: {
        "customized": {
            "writing_model": {"selected": "codex-luna"},
            "prompts": {"issue_improvement_prompt": MARKER},
        },
        "following": ["t3", "opencode"],
        "writing_delta": dict(EMPTY_DELTA),
    }}}

    result = make_transfer(target).apply(file, [ORCHESTRATION])

    assert _section(result, ORCHESTRATION)["outcome"] == "applied"
    assert _section(result, ORCHESTRATION)["skipped"] == []
    _assert_no_prompts(make_transfer(target).export())


def test_a_schema_7_file_is_refused_with_a_version_6_message(target, make_transfer):
    file = {**document(host_settings={"git_name": "Ada"}), "schema_version": 7}
    with pytest.raises(InvalidFile, match="schema version 7.*up to version 6.*Update this Factory"):
        make_transfer(target).preview(file)
