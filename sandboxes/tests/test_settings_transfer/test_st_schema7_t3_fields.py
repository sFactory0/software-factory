"""Settings Export schema 7 drops retired t3.driver_order and t3.models from every older schema."""

import pytest

from sandbox.agent_config._core import load_default
from sandbox.settings_transfer import InvalidFile
from st_support import document

pytestmark = pytest.mark.slow_sandbox

ORCHESTRATION = "orchestration_spec"
KIND = "software-factory-settings-export"
EMPTY_DELTA = {"overrides": [], "additions": [], "hidden": []}


def _section(result, name):
    return next(item for item in result["sections"] if item["id"] == name)


def _legacy_t3(default):
    return {
        **default["t3"],
        "default_thread_env_mode": "local",
        "auto_settle": {"inactive_days": 3, "on_merge": True, "keep_pull_requests": True},
        "favorites": [{"provider": "codex", "model": "gpt-6.1-sol"}],
        "driver_order": ["codex", "claudeAgent"],
        "models": [{
            "provider": "codex", "model": "gpt-6-luna", "label": "Codex · GPT-6 Luna",
            "option_key": "reasoningEffort", "options": ["low", "medium", "high", "xhigh", "max"],
            "default_option": "medium",
        }],
    }


def _file(version, customized):
    spec = {"customized": customized, "following": ["writing_model", "opencode"]}
    if version >= 4:
        spec["writing_delta"] = dict(EMPTY_DELTA)
    return {"kind": KIND, "schema_version": version, "sections": {ORCHESTRATION: spec}}


@pytest.mark.parametrize("schema_version", [1, 2, 3, 4, 5, 6])
def test_schema_1_to_6_customized_t3_migrates_without_retired_fields(target, make_transfer, schema_version):
    default = load_default()
    file = _file(schema_version, {"t3": _legacy_t3(default)})
    expected_t3 = {
        "default_thread_env_mode": "local",
        "auto_settle": {"inactive_days": 3, "on_merge": True, "keep_pull_requests": True},
        "favorites": [{"provider": "codex", "model": "gpt-6.1-sol"}],
    }

    result = make_transfer(target).apply(file, [ORCHESTRATION])

    assert _section(result, ORCHESTRATION)["outcome"] == "applied"
    assert _section(result, ORCHESTRATION)["skipped"] == []
    effective = target.get_agent_config()[0]
    assert effective["t3"] == expected_t3
    assert "driver_order" not in effective["t3"] and "models" not in effective["t3"]
    exported = make_transfer(target).export()
    assert exported["schema_version"] == 7
    assert exported["sections"][ORCHESTRATION]["customized"]["t3"] == expected_t3
    assert "driver_order" not in str(exported)


def test_schema_6_t3_with_only_retired_differences_migrates_to_following_default(target, make_transfer):
    default = load_default()
    legacy = {**default["t3"], "driver_order": ["codex"], "models": []}
    file = _file(6, {"t3": legacy})

    plan = _section(make_transfer(target).preview(file), ORCHESTRATION)
    result = _section(make_transfer(target).apply(file, [ORCHESTRATION]), ORCHESTRATION)

    assert plan["status"] == "unchanged" and plan["skipped"] == []
    assert result["outcome"] == "unchanged"
    effective, states = target.get_agent_config()
    assert effective["t3"] == default["t3"]
    assert states["t3"] == {"state": "following", "default_changed": False}
    assert make_transfer(target).export()["sections"][ORCHESTRATION]["following"] == [
        "t3", "writing_model", "opencode",
    ]


def test_current_export_omits_retired_t3_fields(store, make_transfer):
    default = load_default()
    store.save_agent_config({"t3": {**default["t3"], "favorites": []}})

    exported = make_transfer(store).export()

    assert exported["schema_version"] == 7
    t3 = exported["sections"][ORCHESTRATION]["customized"]["t3"]
    assert t3 == {**default["t3"], "favorites": []}
    assert "driver_order" not in t3 and "models" not in t3


def test_a_schema_8_file_is_refused_with_a_version_7_message(target, make_transfer):
    file = {**document(host_settings={"git_name": "Ada"}), "schema_version": 8}
    with pytest.raises(InvalidFile, match="schema version 8.*up to version 7.*Update this Factory"):
        make_transfer(target).preview(file)
    with pytest.raises(InvalidFile):
        make_transfer(target).apply(file, ["host_settings"])
