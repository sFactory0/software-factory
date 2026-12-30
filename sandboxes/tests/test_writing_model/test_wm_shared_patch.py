"""The stdlib-only Writing Model catalog and T3 settings patch run inside sandboxes."""

import json

import pytest

from shared import writing_model as wm
from sandbox.agent_config._core import load_default, resolve_writing_entry

_DEFAULT = load_default()
_ENTRIES = {row["id"]: row for row in _DEFAULT["models"]["writing"]}


def entry(entry_id, effort=None):
    spec = {
        **_DEFAULT,
        "writing_model": {"selected": entry_id, **({"effort": effort} if effort else {})},
    }
    return resolve_writing_entry(spec)


def settings(**extra):
    base = {"providerInstances": {
        "antigravity": {"driver": "antigravity", "enabled": True},
        "antigravity-secondary": {"driver": "antigravity", "enabled": True},
        "opencode": {"driver": "opencode", "enabled": True},
        "claudeAgent": {"driver": "claudeAgent", "enabled": True},
        "codex": {"driver": "codex", "enabled": True},
    }}
    base.update(extra)
    return base


@pytest.fixture
def signed_in(tmp_path):
    codex, claude = tmp_path / "codex", tmp_path / "claude"
    codex.mkdir(); claude.mkdir()
    (codex / "auth.json").write_text("{}")
    (claude / ".credentials.json").write_text("{}")
    return {"CODEX_HOME": str(codex), "CLAUDE_CONFIG_DIR": str(claude)}


def test_shared_writer_has_no_catalog_and_consumes_spec_entry():
    assert not hasattr(wm, "ENTRIES") and not hasattr(wm, "DEFAULT_ENTRY")
    assert entry("codex-luna", "low")["options"] == [{"id": "reasoningEffort", "value": "low"}]
    assert entry("claude-haiku", "low")["options"] == [{"id": "effort", "value": "low"}]
    assert entry("antigravity-helium", "low")["options"] == [{"id": "thought_level", "value": "low"}]
    assert entry("opencode-go-deepseek", "high")["options"] == [{"id": "variant", "value": "high"}]
    assert entry("opencode-go-hy4-flash", "none")["options"] == [{"id": "variant", "value": "none"}]


def test_antigravity_account_order_is_selection_not_fallback():
    assert wm.resolve_instance("antigravity-helium", entry("antigravity-helium"), settings(), {}) == ("antigravity", "")
    only_secondary = settings()
    del only_secondary["providerInstances"]["antigravity"]
    assert wm.resolve_instance("antigravity-helium", entry("antigravity-helium"), only_secondary, {}) == ("antigravity-secondary", "")
    reordered = {"providerInstances": {
        "antigravity-tertiary": {"driver": "antigravity", "enabled": True},
        "antigravity": {"driver": "antigravity", "enabled": True},
    }}
    assert wm.resolve_instance("antigravity-helium", entry("antigravity-helium"), reordered, {}) == ("antigravity-tertiary", "")
    assert wm.resolve_instance("antigravity-helium", entry("antigravity-helium"), {"providerInstances": {}}, {})[0] is None


def test_codex_and_claude_need_an_enabled_provider_and_a_saved_login(tmp_path, signed_in):
    assert wm.resolve_instance("codex-luna", entry("codex-luna"), settings(), signed_in) == ("codex", "")
    assert wm.resolve_instance("claude-haiku", entry("claude-haiku"), settings(), signed_in) == ("claudeAgent", "")
    empty = {"CODEX_HOME": str(tmp_path / "none"), "CLAUDE_CONFIG_DIR": str(tmp_path / "none")}
    assert "no saved login" in wm.resolve_instance("codex-luna", entry("codex-luna"), settings(), empty)[1]
    assert "no saved login" in wm.resolve_instance("claude-haiku", entry("claude-haiku"), settings(), empty)[1]
    disabled = settings()
    disabled["providerInstances"]["codex"]["enabled"] = False
    assert "not enabled" in wm.resolve_instance("codex-luna", entry("codex-luna"), disabled, signed_in)[1]
    assert wm.resolve_instance("opencode-go-deepseek", entry("opencode-go-deepseek"), settings(), {}) == ("opencode", "")
    assert wm.resolve_instance("opencode-go-hy4-flash", entry("opencode-go-hy4-flash"), settings(), {}) == ("opencode", "")
    assert wm.resolve_instance("nope", {}, settings(), {})[0] is None


def test_apply_overwrites_both_selections_with_options(signed_in):
    data = settings(sourceControlWriterModelSelection={"instanceId": "codex", "model": "user-choice"})
    changed, message = wm.apply(data, entry("codex-luna", "low"), signed_in)
    assert changed and "Codex" in message
    expected = {"instanceId": "codex", "model": "gpt-6-luna", "options": [{"id": "reasoningEffort", "value": "low"}]}
    assert data["sourceControlWriterModelSelection"] == expected == data["textGenerationModelSelection"]
    assert data["sourceControlWriterModelSelection"] is not data["textGenerationModelSelection"]
    assert wm.apply(data, entry("codex-luna", "low"), signed_in)[0] is False


def test_apply_writes_hy4_flash_with_default_none_variant_to_both_selections():
    data = settings()
    changed, message = wm.apply(data, entry("opencode-go-hy4-flash", "none"), {})
    assert changed and "OpenCode Go · HY 4.1 Flash" in message
    expected = {
        "instanceId": "opencode",
        "model": "opencode-go/hy4-flash",
        "options": [{"id": "variant", "value": "none"}],
    }
    assert data["sourceControlWriterModelSelection"] == expected == data["textGenerationModelSelection"]
    assert data["sourceControlWriterModelSelection"] is not data["textGenerationModelSelection"]
    assert wm.apply(data, entry("opencode-go-hy4-flash", "none"), {})[0] is False


def test_unusable_model_leaves_t3_selection_untouched_and_says_why(tmp_path):
    original = {"instanceId": "antigravity", "model": "gemini-helium"}
    data = settings(sourceControlWriterModelSelection=dict(original), textGenerationModelSelection=dict(original))
    changed, message = wm.apply(data, entry("codex-luna"), {"CODEX_HOME": str(tmp_path)})
    assert not changed and "not usable" in message and "no saved login" in message
    assert data["sourceControlWriterModelSelection"] == original


def test_patch_file_is_atomic_and_reports_machine_readable_results(tmp_path):
    path = tmp_path / "settings.json"
    assert wm.patch_file(str(path), entry("antigravity-helium", "low"), {})["message"].endswith("does not exist yet")
    path.write_text(json.dumps(settings(keep="me")))
    result = wm.patch_file(str(path), entry("antigravity-helium", "low"), {})
    assert result == {"ok": True, "changed": True, "message": result["message"]}
    saved = json.loads(path.read_text())
    assert saved["keep"] == "me" and saved["textGenerationModelSelection"]["model"] == "gemini-helium"
    assert saved["textGenerationModelSelection"]["options"] == [{"id": "thought_level", "value": "low"}]
    assert wm.patch_file(str(path), entry("antigravity-helium", "low"), {})["changed"] is False
    assert wm.patch_file(str(path), entry("codex-luna"), {"CODEX_HOME": str(tmp_path)})["ok"] is False
    assert list(tmp_path.glob(".settings-*")) == []
    path.write_text("not json")
    assert wm.patch_file(str(path), entry("antigravity-helium", "low"), {})["ok"] is False
