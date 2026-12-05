"""The stdlib-only Writing Model catalog and T3 settings patch run inside sandboxes."""

import json

import pytest

from shared import writing_model as wm
from sandbox.agent_config._core import load_default

_ENTRIES = {row["id"]: row for row in load_default()["models"]["writing"]}


def entry(entry_id):
    return _ENTRIES[entry_id]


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
    assert entry("codex-luna")["options"] == [{"id": "reasoningEffort", "value": "low"}]
    assert entry("claude-haiku")["options"] == [{"id": "effort", "value": "low"}]


def test_antigravity_account_order_is_selection_not_fallback():
    assert wm.resolve_instance("antigravity-hydrogen-low", entry("antigravity-hydrogen-low"), settings(), {}) == ("antigravity", "")
    only_secondary = settings()
    del only_secondary["providerInstances"]["antigravity"]
    assert wm.resolve_instance("antigravity-hydrogen-low", entry("antigravity-hydrogen-low"), only_secondary, {}) == ("antigravity-secondary", "")
    reordered = {"providerInstances": {
        "antigravity-tertiary": {"driver": "antigravity", "enabled": True},
        "antigravity": {"driver": "antigravity", "enabled": True},
    }}
    assert wm.resolve_instance("antigravity-hydrogen-low", entry("antigravity-hydrogen-low"), reordered, {}) == ("antigravity-tertiary", "")
    assert wm.resolve_instance("antigravity-hydrogen-low", entry("antigravity-hydrogen-low"), {"providerInstances": {}}, {})[0] is None


def test_codex_and_claude_need_an_enabled_provider_and_a_saved_login(tmp_path, signed_in):
    assert wm.resolve_instance("codex-luna", entry("codex-luna"), settings(), signed_in) == ("codex", "")
    assert wm.resolve_instance("claude-haiku", entry("claude-haiku"), settings(), signed_in) == ("claudeAgent", "")
    empty = {"CODEX_HOME": str(tmp_path / "none"), "CLAUDE_CONFIG_DIR": str(tmp_path / "none")}
    assert "no saved login" in wm.resolve_instance("codex-luna", entry("codex-luna"), settings(), empty)[1]
    assert "no saved login" in wm.resolve_instance("claude-haiku", entry("claude-haiku"), settings(), empty)[1]
    disabled = settings()
    disabled["providerInstances"]["codex"]["enabled"] = False
    assert "not enabled" in wm.resolve_instance("codex-luna", entry("codex-luna"), disabled, signed_in)[1]
    assert wm.resolve_instance("opencode-mimo-free", entry("opencode-mimo-free"), settings(), {}) == ("opencode", "")
    assert wm.resolve_instance("opencode-go-deepseek", entry("opencode-go-deepseek"), settings(), {}) == ("opencode", "")
    assert wm.resolve_instance("nope", {}, settings(), {})[0] is None


def test_apply_overwrites_both_selections_with_options(signed_in):
    data = settings(sourceControlWriterModelSelection={"instanceId": "codex", "model": "user-choice"})
    changed, message = wm.apply(data, entry("codex-luna"), signed_in)
    assert changed and "Codex" in message
    expected = {"instanceId": "codex", "model": "gpt-6-luna", "options": [{"id": "reasoningEffort", "value": "low"}]}
    assert data["sourceControlWriterModelSelection"] == expected == data["textGenerationModelSelection"]
    assert data["sourceControlWriterModelSelection"] is not data["textGenerationModelSelection"]
    assert wm.apply(data, entry("codex-luna"), signed_in)[0] is False


def test_unusable_model_leaves_t3_selection_untouched_and_says_why(tmp_path):
    original = {"instanceId": "antigravity", "model": "gemini-4-hydrogen-low"}
    data = settings(sourceControlWriterModelSelection=dict(original), textGenerationModelSelection=dict(original))
    changed, message = wm.apply(data, entry("codex-luna"), {"CODEX_HOME": str(tmp_path)})
    assert not changed and "not usable" in message and "no saved login" in message
    assert data["sourceControlWriterModelSelection"] == original


def test_patch_file_is_atomic_and_reports_machine_readable_results(tmp_path):
    path = tmp_path / "settings.json"
    assert wm.patch_file(str(path), entry("antigravity-hydrogen-low"), {})["message"].endswith("does not exist yet")
    path.write_text(json.dumps(settings(keep="me")))
    result = wm.patch_file(str(path), entry("antigravity-hydrogen-low"), {})
    assert result == {"ok": True, "changed": True, "message": result["message"]}
    saved = json.loads(path.read_text())
    assert saved["keep"] == "me" and saved["textGenerationModelSelection"]["model"] == "gemini-4-hydrogen-low"
    assert wm.patch_file(str(path), entry("antigravity-hydrogen-low"), {})["changed"] is False
    assert wm.patch_file(str(path), entry("codex-luna"), {"CODEX_HOME": str(tmp_path)})["ok"] is False
    assert list(tmp_path.glob(".settings-*")) == []
    path.write_text("not json")
    assert wm.patch_file(str(path), entry("antigravity-hydrogen-low"), {})["ok"] is False
