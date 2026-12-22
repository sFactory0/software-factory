"""Builder catalog defaults are resolved from the effective Orchestration Spec."""

from __future__ import annotations

from sandbox.agent_config._core import load_default
from sandbox.apps import CreateAppPayload, FactoryAppRecord, FactoryStateStore, LaunchCoordinator
from sandbox.apps._models import _default_builder_entry_for, build_factory_app_record


def _custom_builder_catalog() -> list[dict]:
    catalog = [dict(row) for row in load_default()["models"]["builder"]]
    catalog[0]["is_default"] = False
    catalog[1]["is_default"] = True
    return catalog


def test_custom_builder_default_flows_into_coordinator(tmp_path):
    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    catalog = _custom_builder_catalog()
    models = store.get_agent_config()[0]["models"]
    store.save_agent_config({"models": {**models, "builder": catalog}})

    payload = CreateAppPayload.model_validate({"prompt": "Build a tracker"})
    app, _ = LaunchCoordinator(store=store, env={}).create_and_dispatch(payload)

    assert (app.provider, app.model, app.thought_level) == ("antigravity", "claude-sonnet-4-6", "high")


def test_builder_launch_records_no_fallback_sequence(tmp_path):
    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    payload = CreateAppPayload.model_validate({
        "prompt": "Build a tracker",
        "fallback": {"mode": "custom", "sequence": [
            {"provider": "codex", "instance_id": "codex", "model": "gpt-6-luna"},
        ]},
    })

    app, _ = LaunchCoordinator(store=store, env={}).create_and_dispatch(payload)

    assert app.fallback_sequence == []
    assert store.get_app(app.app_id).fallback_sequence == []


def test_build_record_uses_first_catalog_row_when_no_default_is_marked():
    catalog = _custom_builder_catalog()
    catalog[1]["is_default"] = False
    payload = CreateAppPayload.model_validate({"prompt": "Build a tracker"})

    app = build_factory_app_record(
        payload,
        app_id="app_first",
        request_id="req_first",
        repo_full=None,
        builder_catalog=catalog,
    )

    assert (app.provider, app.model) == (catalog[0]["provider"], catalog[0]["model"])


def test_explicit_model_fields_override_default_and_partial_omission_is_filled():
    catalog = _custom_builder_catalog()
    explicit = CreateAppPayload.model_validate({
        "prompt": "Build a tracker",
        "provider": "codex",
        "model": "gpt-5.4",
    })
    explicit_app = build_factory_app_record(
        explicit,
        app_id="app_explicit",
        request_id="req_explicit",
        repo_full=None,
        builder_catalog=catalog,
    )
    assert (explicit_app.provider, explicit_app.model) == ("codex", "gpt-5.4")

    partial = CreateAppPayload.model_validate({"prompt": "Build a tracker", "provider": "codex"})
    partial_app = build_factory_app_record(
        partial,
        app_id="app_partial",
        request_id="req_partial",
        repo_full=None,
        builder_catalog=catalog,
    )
    assert (partial_app.provider, partial_app.model) == ("codex", "claude-sonnet-4-6")


def test_standalone_model_defaults_remain_backwards_compatible():
    default = next(row for row in load_default()["models"]["builder"] if row["is_default"])

    payload = CreateAppPayload(prompt="Build a tracker")
    app = FactoryAppRecord(app_id="app_standalone", slug="standalone", title="Standalone")

    assert (payload.provider, payload.model) == (default["provider"], default["model"])
    assert (app.provider, app.model) == (default["provider"], default["model"])
