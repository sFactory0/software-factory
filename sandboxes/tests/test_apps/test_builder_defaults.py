"""Retired Builder defaults leave no spec-catalog fallback for Factory App launches."""

from __future__ import annotations

from sandbox.agent_config._core import load_default
from sandbox.apps import CreateAppPayload, FactoryAppRecord
from sandbox.apps._models import build_factory_app_record, resolve_default_thought_level


def test_builtin_default_has_no_builder_catalog():
    assert "builder" not in load_default()["models"]


def test_create_payload_and_record_keep_provider_and_model_optional():
    payload = CreateAppPayload.model_validate({"prompt": "Build a tracker"})
    app = FactoryAppRecord(app_id="app_standalone", slug="standalone", title="Standalone")

    assert payload.provider is None and payload.model is None
    assert app.provider is None and app.model is None


def test_build_record_keeps_explicit_model_fields_and_does_not_fill_partial_ones():
    record = build_factory_app_record(
        CreateAppPayload.model_validate({
            "prompt": "Build a tracker", "provider": "codex", "model": "gpt-5.4", "thought_level": "high",
        }),
        app_id="app_explicit",
        request_id="req_explicit",
        repo_full=None,
    )
    assert (record.provider, record.model, record.thought_level) == ("codex", "gpt-5.4", "high")

    partial = build_factory_app_record(
        CreateAppPayload.model_validate({"prompt": "Build a tracker", "provider": "codex"}),
        app_id="app_partial",
        request_id="req_partial",
        repo_full=None,
    )
    assert (partial.provider, partial.model, partial.thought_level) == ("codex", None, None)


def test_resolve_default_thought_level_returns_only_an_explicit_level():
    assert resolve_default_thought_level("antigravity", "gemini-helium") is None
    assert resolve_default_thought_level("antigravity", "gemini-helium", "  ") is None
    assert resolve_default_thought_level("antigravity", "gemini-helium", "high") == "high"
