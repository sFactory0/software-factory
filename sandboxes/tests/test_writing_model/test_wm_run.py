"""Writing Model execution for Scratchpad Issues: one model, no fallback, credential-safe failures."""

import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from sandbox.apps._store import FactoryStateStore
from sandbox.quotas._models import QuotaError
from sandbox.writing_model import WritingModelUnavailable, run_writing_json
from sandbox.writing_model import _opencode, _run

PAYLOAD = {"kind": "bug", "title": "Title", "body": "Body", "questions": []}


@pytest.fixture
def store(tmp_path):
    return FactoryStateStore(root_dir=tmp_path)


def choose(store, entry):
    store.save_factory_settings(entry, None)


def test_parse_json_object_tolerates_fences_and_chatter():
    text = json.dumps(PAYLOAD)
    assert _run.parse_json_object(f"```json\n{text}\n```") == PAYLOAD
    assert _run.parse_json_object(f"Sure!\n{text}\nDone") == PAYLOAD
    for bad in ("", "no json", "[1, 2]", "{broken"):
        with pytest.raises(ValueError):
            _run.parse_json_object(bad)


def test_default_model_is_antigravity_and_runs_through_one_account(store, monkeypatch):
    accounts = [("Primary", "t1"), ("Secondary", "t2"), ("Tertiary", "t3")]
    profile = MagicMock()
    profile.generate.return_value = json.dumps(PAYLOAD)
    with patch("sandbox.quotas._antigravity.configured_profiles", return_value=accounts), \
         patch("sandbox.quotas._antigravity.AntigravityProfile", return_value=profile) as cls:
        payload, label = run_writing_json("prompt", store=store)
    assert payload == PAYLOAD and "Hydrogen" in label
    cls.assert_called_once_with("t1")  # Primary (first configured account) is used; the others are never tried
    profile.generate.assert_called_once_with("prompt")


@pytest.mark.parametrize("entry, module, model, effort", [
    ("codex-luna", "_codex", "gpt-6-luna", "low"),
    ("claude-haiku", "_claude", "claude-haiku-5-5", "low"),
])
def test_codex_and_claude_use_profile_b_with_the_configured_model(store, entry, module, model, effort):
    choose(store, entry)
    profile = MagicMock()
    profile.generate.return_value = json.dumps(PAYLOAD)
    opener = MagicMock()
    opener.return_value.__enter__.return_value = profile
    with patch(f"sandbox.quotas.{module}.open_profile", opener):
        payload, _ = run_writing_json("prompt", store=store)
    assert payload == PAYLOAD
    opener.assert_called_once_with(store)
    profile.generate.assert_called_once_with("prompt", model, effort)


def test_failure_never_falls_back_and_hides_provider_output(store):
    choose(store, "codex-luna")
    opener = MagicMock(side_effect=QuotaError("Codex B is unavailable: active or unknown owner, or login in progress"))
    with patch("sandbox.quotas._codex.open_profile", opener), \
         patch("sandbox.writing_model._run.run_opencode") as opencode, \
         patch("sandbox.quotas._antigravity.configured_profiles") as agy:
        with pytest.raises(WritingModelUnavailable, match="Codex B is unavailable") as error:
            run_writing_json("prompt", store=store)
    assert "Your draft is saved" in str(error.value) and "GPT-6 Luna" in str(error.value)
    opencode.assert_not_called(); agy.assert_not_called()
    opener.side_effect = RuntimeError("secret stack detail")
    with patch("sandbox.quotas._codex.open_profile", opener):
        with pytest.raises(WritingModelUnavailable) as generic:
            run_writing_json("prompt", store=store)
    assert "secret" not in str(generic.value)


def test_oversized_prompt_is_rejected_before_any_provider_work(store):
    with patch("sandbox.quotas._antigravity.configured_profiles") as agy:
        with pytest.raises(ValueError, match="exceed"):
            run_writing_json("x" * (_run.MAX_PROMPT_CHARS + 1), store=store)
    agy.assert_not_called()


def test_opencode_runs_with_no_credentials_or_tool_access(store, monkeypatch):
    choose(store, "opencode-mimo-free")
    monkeypatch.setenv("GH_TOKEN", "private-github-token")
    monkeypatch.setenv("OPENCODE_API_KEY", "paid-key")
    output = json.dumps({"type": "text", "part": {"type": "text", "text": json.dumps(PAYLOAD)}})
    with patch("sandbox.opencode.SignInService.export", return_value="sk-go-secret"), \
         patch("sandbox.writing_model._opencode.resolve_opencode_binary", return_value="opencode"), \
         patch("sandbox.writing_model._opencode.subprocess.run",
               return_value=SimpleNamespace(returncode=0, stdout=output, stderr="")) as run:
        payload, label = run_writing_json("prompt", store=store)
    assert payload == PAYLOAD and "OpenCode" in label
    assert run.call_args.args[0][-3:-1] == ["-m", "opencode/mimo-v2.6-flash-free"]
    env = run.call_args.kwargs["env"]
    assert "GH_TOKEN" not in env and "OPENCODE_API_KEY" not in env
    assert "OPENCODE_GO_API_KEY" not in env
    config = json.loads(env["OPENCODE_CONFIG_CONTENT"])
    assert "provider" not in config
    assert config["permissions"] == [
        {"action": "*", "resource": "*", "effect": "deny"}]
    assert run.call_args.kwargs["cwd"] == env["HOME"]


def test_opencode_go_uses_the_saved_sign_in_and_no_other_credentials(store, monkeypatch):
    choose(store, "opencode-go-deepseek")
    monkeypatch.setenv("FACTORY_BACKEND_LOCAL", "1")
    monkeypatch.setenv("GH_TOKEN", "private-github-token")
    output = json.dumps({"type": "text", "part": {"type": "text", "text": json.dumps(PAYLOAD)}})
    with patch("sandbox.opencode.SignInService.export", return_value="sk-go-secret"), \
         patch("sandbox.writing_model._opencode.resolve_opencode_binary", return_value="opencode"), \
         patch("sandbox.writing_model._opencode.subprocess.run",
               return_value=SimpleNamespace(returncode=0, stdout=output, stderr="")) as run:
        payload, label = run_writing_json("prompt", store=store)
    assert payload == PAYLOAD and "DeepSeek" in label
    assert run.call_args.args[0][-3:-1] == ["-m", "opencode-go/deepseek-v4.1-flash"]
    env = run.call_args.kwargs["env"]
    assert env["OPENCODE_GO_API_KEY"] == "sk-go-secret"
    assert "GH_TOKEN" not in env
    assert json.loads(env["OPENCODE_CONFIG_CONTENT"])["provider"] == {
        "opencode-go": {"env": ["{env:OPENCODE_GO_API_KEY}"]}}


def test_opencode_go_without_a_sign_in_is_actionable(store, monkeypatch):
    choose(store, "opencode-go-deepseek")
    monkeypatch.setenv("FACTORY_BACKEND_LOCAL", "1")
    with patch("sandbox.opencode.SignInService.export", return_value=None), \
         patch("sandbox.writing_model._run.run_opencode") as run:
        with pytest.raises(WritingModelUnavailable, match="OpenCode Go sign-in"):
            run_writing_json("prompt", store=store)
    run.assert_not_called()


def test_opencode_free_limit_is_actionable_and_does_not_expose_cli_output():
    output = json.dumps({"type": "step_start"}) + "\n" + json.dumps({
        "type": "error", "error": {"message": "Free usage limit reached. Connect a provider or switch models."}})
    with patch("sandbox.writing_model._opencode.resolve_opencode_binary", return_value="opencode"), \
         patch("sandbox.writing_model._opencode.subprocess.run",
               return_value=SimpleNamespace(returncode=1, stdout=output, stderr="private diagnostic")):
        with pytest.raises(WritingModelUnavailable, match="free usage limit") as error:
            _opencode.run_opencode("m", "prompt")
    assert "private diagnostic" not in str(error.value)
    assert "choose another Writing Model" in str(error.value)
