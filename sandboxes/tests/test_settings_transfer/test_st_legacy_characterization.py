"""Pin the transfer contract for moved values and the retired Model Fallback, Work on Issues Template and Prompts (ADR 0239)."""

from st_support import document
import pytest

pytestmark = pytest.mark.slow_sandbox

ORCHESTRATION = "orchestration_spec"


def test_export_carries_moved_writing_model_only_in_the_spec(store, make_transfer):
    store.save_factory_settings("codex-luna", None)

    exported = make_transfer(store).export()

    assert exported["sections"]["factory_settings"] == {"default_repository": None}
    assert exported["sections"][ORCHESTRATION]["customized"] == {
        "writing_model": {"selected": "codex-luna"},
    }
    assert "writing_model" not in exported["sections"]["factory_settings"]
    assert "prompts" not in exported["sections"][ORCHESTRATION]["customized"]
    assert "prompts" not in exported["sections"][ORCHESTRATION]["following"]


def test_export_never_carries_retired_model_fallback_template_or_prompt_values(store, make_transfer):
    exported = make_transfer(store).export()

    assert "model_fallback" not in exported["sections"]
    spec = exported["sections"][ORCHESTRATION]
    assert "fallback" not in spec["customized"] and "fallback" not in spec["following"]
    assert "prompts" not in spec["customized"] and "prompts" not in spec["following"]
    assert "work_on_issues_template" not in exported["sections"]["factory_settings"]
    assert "issue_improvement_prompt" not in exported["sections"]["factory_settings"]


def test_schema1_factory_values_migrate_into_spec_sections_and_retired_values_are_ignored(target, make_transfer):
    legacy = document(factory_settings={
        "writing_model": "codex-luna",
        "work_on_issues_template": "New template {{issues}}",
        "issue_improvement_prompt": "New improve prompt",
        "default_repository": None,
    }, model_fallback={
        "enabled": True,
        "rules": [{"provider": "codex", "model": "gpt-6-luna", "sequence": [
            {"provider": "claude", "instance_id": "claudeAgent", "model": "claude-haiku-5-5", "options": {}}
        ]}],
    })

    result = make_transfer(target).apply(legacy, [ORCHESTRATION])

    assert result["sections"][0]["outcome"] == "applied"
    effective = target.get_agent_config()[0]
    assert effective["writing_model"]["selected"] == "codex-luna"
    assert "prompts" not in effective and "fallback" not in effective
    assert "New improve prompt" not in str(make_transfer(target).export())
