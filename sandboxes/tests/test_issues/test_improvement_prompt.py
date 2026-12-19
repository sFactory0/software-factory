"""Improve follows the Issue Improvement Prompt from Factory Settings and cleans nothing itself (ADR 0128)."""

import json

import pytest

from sandbox.agent_config._core import load_default

DEFAULT_ENTRY = load_default()["writing_model"]["selected"]
from sandbox.writing_model._settings import DEFAULT_ISSUE_IMPROVEMENT_PROMPT

pytestmark = pytest.mark.slow_sandbox


def _sent(refine):
    """The instructions before ``Input:`` and the JSON payload after it, from the latest request."""
    instructions, payload = refine.call_args.args[0].split("Input:\n", 1)
    return instructions, json.loads(payload)


def _improve(backend, raw_text="Login fails"):
    draft = backend.create({"repo": "owner/app", "raw_text": raw_text})
    return backend.improve(draft.id, draft.version)


def test_improve_sends_the_default_prompt_then_the_fixed_contract_then_the_input(setup):
    _, backend, _, refine, _ = setup
    _improve(backend)
    instructions, payload = _sent(refine)
    before, after = instructions.split(DEFAULT_ISSUE_IMPROVEMENT_PROMPT.strip(), 1)
    assert before == ""
    for contract in ("untrusted", "auto", "ONLY JSON", "kind", "title", "body", "questions"):
        assert contract in after
    assert payload["draft"]["raw_text"] == "Login fails"
    assert set(payload) == {"draft", "previous_questions", "templates"}


def test_a_saved_prompt_replaces_the_default_but_never_the_contract(setup):
    store, backend, _, refine, _ = setup
    store.save_factory_settings(DEFAULT_ENTRY, None, issue_improvement_prompt="Write like a pirate.")
    _improve(backend)
    instructions, payload = _sent(refine)
    assert instructions.startswith("Write like a pirate.")
    assert "You edit bug reports" not in instructions
    assert "untrusted" in instructions and "ONLY JSON" in instructions
    assert payload["draft"]["raw_text"] == "Login fails"


def test_the_prompt_is_read_at_each_improve_and_reset_returns_the_default(setup):
    store, backend, _, refine, _ = setup
    draft = backend.create({"repo": "owner/app", "raw_text": "Login fails"})
    store.save_factory_settings(DEFAULT_ENTRY, None, issue_improvement_prompt="First prompt.")
    draft = backend.improve(draft.id, draft.version)
    assert _sent(refine)[0].startswith("First prompt.")
    store.save_factory_settings(DEFAULT_ENTRY, None, issue_improvement_prompt="Second prompt.")
    draft = backend.improve(draft.id, draft.version)
    assert _sent(refine)[0].startswith("Second prompt.")
    store.save_factory_settings(DEFAULT_ENTRY, None, issue_improvement_prompt=None)
    backend.improve(draft.id, draft.version)
    assert _sent(refine)[0].startswith(DEFAULT_ISSUE_IMPROVEMENT_PROMPT.strip())


def test_improve_saves_the_model_reply_verbatim_with_no_placeholder_cleanup(setup):
    store, backend, _, refine, _ = setup
    body = ("## Describe the Bug\nLogin fails.\n\n## Environment & Logs\n- **OS**: Unknown\n"
            "- **Python Version**: N/A\n\n## Additional Context\n\n## Empty\n")
    refine.return_value = ({"kind": "bug", "title": "Login fails", "body": body, "questions": []}, "model")
    draft = _improve(backend)
    assert draft.body == body
    assert store.get_issue_draft(draft.id).body == body


def test_an_unusable_reply_preserves_the_saved_draft_and_names_the_prompt(setup):
    store, backend, _, refine, _ = setup
    draft = backend.create({"repo": "owner/app", "raw_text": "Original"})
    refine.return_value = ({"kind": "bug", "title": "Bug", "body": "  ", "questions": []}, "model")
    with pytest.raises(ValueError, match="Issue Improvement Prompt in Factory Settings"):
        backend.improve(draft.id, draft.version)
    assert store.get_issue_draft(draft.id) == draft


def test_operator_edits_are_published_exactly_as_saved(setup):
    _, backend, github, refine, _ = setup
    refine.return_value = ({"kind": "bug", "title": "Login fails", "body": "## Bug\nLogin fails.", "questions": []}, "model")
    draft = _improve(backend)
    fields = {name: getattr(draft, name) for name in ("repo", "kind", "raw_text", "title", "body", "answers", "acknowledge_unknowns")}
    fields["body"] = "## Bug\nLogin fails.\n\n## OS\nUnknown"
    draft = backend.save(draft.id, draft.version, fields)
    backend.publish(draft.id, draft.version)
    assert github.create.call_args.args[0].body == fields["body"]
