"""Writing Model execution for Scratchpad Issues: one model, no fallback, credential-safe failures.

Sign-ins are real: each test writes a card into a temporary Factory store and the call leases it. Only the provider's
own process or request is replaced, so what the tests check is the lease, the credential the call ran with, and what
was (not) saved afterwards.
"""

import json
import time
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from sandbox.apps._store import FactoryStateStore
from sandbox.quotas import _antigravity as agy
from sandbox.quotas._claude import ClaudeQuotaProfile
from sandbox.quotas._codex import CodexProfile
from sandbox.sign_ins import SignIns
from sandbox.writing_model import WritingModelUnavailable, run_writing_json
from sandbox.writing_model import _opencode, _run
from shared.antigravity_client import ANTIGRAVITY_CLIENT_ID, ANTIGRAVITY_CLIENT_SECRET

pytestmark = pytest.mark.slow_sandbox


PAYLOAD = {"kind": "bug", "title": "Title", "body": "Body", "questions": []}
CODEX_FILES = {"auth.json": b'{"tokens":{"access_token":"synthetic-codex"}}'}
CLAUDE_FILES = {
    ".credentials.json": b'{"claudeAiOauth":{"accessToken":"synthetic-claude"}}',
    ".claude.json": b'{"oauthAccount":{"emailAddress":"synthetic"}}',
}
OPENCODE_FILES = {"key": b"sk-go-secret"}


@pytest.fixture
def store(tmp_path):
    return FactoryStateStore(root_dir=tmp_path)


def choose(store, entry):
    store.save_factory_settings(entry, None)


def antigravity_files(refresh: str) -> dict:
    fields = {"access_token": "synthetic-access", "refresh_token": refresh, "expires_at": time.time() + 3600,
              "client_id": ANTIGRAVITY_CLIENT_ID, "client_secret": ANTIGRAVITY_CLIENT_SECRET}
    return {"credentials.json": json.dumps(fields).encode("utf-8")}


def sign_in(store, provider: str, files: dict, *, identity=None, name: str = "Work"):
    """A card with one Sign-in holding ``files``, written the way a verified login writes it. Returns (signs, id)."""
    signs = SignIns(store.database)
    card = signs.create_account(provider, name)
    sign_in_id = card["sign_ins"][0]["id"]
    signs.set_credentials(sign_in_id, files, identity=identity)
    return signs, sign_in_id


def leases_of(signs, provider: str) -> list[str]:
    return [lease["label"] for card in signs.accounts(provider)
            for sign_in in card["sign_ins"] for lease in sign_in["leases"]]


def stored_files(store, sign_in_id: str) -> dict:
    """The blobs as the store holds them, read from the store itself: nothing a call did may change them."""
    with store.database.read() as conn:
        raw = conn.execute("SELECT credentials FROM sign_ins WHERE id=?", (sign_in_id,)).fetchone()["credentials"]
    return {name: text.encode("utf-8") for name, text in json.loads(raw).items()}


@pytest.fixture
def antigravity_calls(monkeypatch):
    """Each Antigravity call: the refresh token it ran with, and the request it was given."""
    calls = []

    def generate(self, prompt, model=agy.MODEL, effort="low"):
        refresh = json.loads(self.source.current_blobs()["credentials.json"])["refresh_token"]
        calls.append({"refresh": refresh, "prompt": prompt, "model": model, "effort": effort})
        return json.dumps(PAYLOAD)

    monkeypatch.setattr(agy.AntigravityProfile, "generate", generate)
    return calls


@pytest.fixture
def leased_profiles(monkeypatch):
    """Each Codex or Claude call: the provider, the credential file its home held, and the request it was given."""
    calls = []

    def codex_generate(self, prompt, model, effort="low"):
        calls.append(("codex", (self.home / "auth.json").read_bytes(), prompt, model, effort))
        return json.dumps(PAYLOAD)

    def claude_generate(self, prompt, model, effort="low"):
        calls.append(("claude", self.initial_creds, prompt, model, effort))
        return json.dumps(PAYLOAD)

    monkeypatch.setattr(CodexProfile, "generate", codex_generate)
    monkeypatch.setattr(ClaudeQuotaProfile, "generate", claude_generate)
    return calls


def test_parse_json_object_tolerates_fences_and_chatter():
    text = json.dumps(PAYLOAD)
    assert _run.parse_json_object(f"```json\n{text}\n```") == PAYLOAD
    assert _run.parse_json_object(f"Sure!\n{text}\nDone") == PAYLOAD
    for bad in ("", "no json", "[1, 2]", "{broken"):
        with pytest.raises(ValueError):
            _run.parse_json_object(bad)


def test_default_model_is_antigravity_and_runs_through_the_first_ready_sign_in(store, antigravity_calls):
    signs, first = sign_in(store, "antigravity", antigravity_files("first-refresh"), identity="google-sub-0001", name="Primary")
    sign_in(store, "antigravity", antigravity_files("second-refresh"), identity="google-sub-0002", name="Secondary")
    signs.mark_sign_in_required(first)

    payload, label = run_writing_json("prompt", store=store)

    assert payload == PAYLOAD and "Hydrogen" in label
    assert antigravity_calls == [
        {"refresh": "second-refresh", "prompt": "prompt", "model": "gemini-4-hydrogen", "effort": "low"}]
    assert leases_of(signs, "antigravity") == []


def test_antigravity_forwards_the_saved_effort(store, antigravity_calls):
    store.save_agent_config({"writing_model": {"selected": "antigravity-hydrogen", "effort": "high"}})
    sign_in(store, "antigravity", antigravity_files("only-refresh"), identity="google-sub-0001")

    run_writing_json("prompt", store=store)

    assert [call["effort"] for call in antigravity_calls] == ["high"]


def test_claude_ultrathink_is_forwarded_to_the_cli(store):
    claude_profile = ClaudeQuotaProfile(b'{"claudeAiOauth":{"accessToken":"tok"}}')
    with patch.object(claude_profile, "_invoke", return_value=SimpleNamespace(returncode=0, stdout=json.dumps(PAYLOAD))) as invoke:
        claude_profile.generate("prompt", "claude-haiku-5-5", "ultrathink")
    assert invoke.call_args.args[0] == ["claude", "-p", "--model", "claude-haiku-5-5", "--no-session-persistence", "--tools", ""]
    assert invoke.call_args.kwargs["text"] == "Ultrathink:\nprompt"


@pytest.mark.parametrize("entry, provider, files, model, effort", [
    ("codex-luna", "codex", CODEX_FILES, "gpt-6-luna", "medium"),
    ("claude-haiku", "claude", CLAUDE_FILES, "claude-haiku-5-5", "medium"),
])
def test_codex_and_claude_run_on_their_eligible_sign_in_with_the_configured_model(
        store, leased_profiles, entry, provider, files, model, effort):
    choose(store, entry)
    signs, sign_in_id = sign_in(store, provider, files, identity="user@example.invalid")
    before = stored_files(store, sign_in_id)

    payload, _ = run_writing_json("prompt", store=store)

    assert payload == PAYLOAD
    leased_file = files["auth.json"] if provider == "codex" else files[".credentials.json"]
    assert leased_profiles == [(provider, leased_file, "prompt", model, effort)]
    assert stored_files(store, sign_in_id) == before, "a call that rotated nothing saves nothing"
    assert leases_of(signs, provider) == []


def test_a_provider_with_no_sign_in_is_refused_and_no_other_provider_is_tried(store, monkeypatch):
    choose(store, "codex-luna")
    opencode = MagicMock()
    monkeypatch.setattr(_run, "run_opencode", opencode)

    with pytest.raises(WritingModelUnavailable, match="GPT-6 Luna") as error:
        run_writing_json("prompt", store=store)

    assert "no Codex sign-in is configured" in str(error.value) and "Your draft is saved" in str(error.value)
    opencode.assert_not_called()


def test_a_sign_in_in_use_by_another_run_is_reported_as_retry_later(store, monkeypatch):
    choose(store, "codex-luna")
    signs, _ = sign_in(store, "codex", CODEX_FILES, identity="user@example.invalid")
    signs.lease("codex", consumer_kind="automation_run", consumer_label="Automation run", ttl_seconds=600)

    with pytest.raises(WritingModelUnavailable, match="in use by another run"):
        run_writing_json("prompt", store=store)


def test_a_failing_call_is_reported_generically_and_never_falls_back(store, monkeypatch):
    choose(store, "codex-luna")
    signs, _ = sign_in(store, "codex", CODEX_FILES, identity="user@example.invalid")
    monkeypatch.setattr(CodexProfile, "generate", MagicMock(side_effect=RuntimeError("secret stack detail")))
    opencode = MagicMock()
    monkeypatch.setattr(_run, "run_opencode", opencode)

    with pytest.raises(WritingModelUnavailable) as generic:
        run_writing_json("prompt", store=store)

    assert "secret" not in str(generic.value) and "Your draft is saved" in str(generic.value)
    opencode.assert_not_called()
    assert leases_of(signs, "codex") == [], "a failed call still releases its lease"


def test_oversized_prompt_is_rejected_before_any_provider_work(store, monkeypatch):
    calls = MagicMock()
    monkeypatch.setattr(_run, "_ADAPTERS", {name: calls for name in _run._ADAPTERS})

    with pytest.raises(ValueError, match="exceed"):
        run_writing_json("x" * (_run.MAX_PROMPT_CHARS + 1), store=store)
    calls.assert_not_called()


def test_opencode_runs_with_no_credentials_or_tool_access(monkeypatch):
    monkeypatch.setenv("GH_TOKEN", "private-github-token")
    monkeypatch.setenv("OPENCODE_API_KEY", "paid-key")
    output = json.dumps({"type": "text", "part": {"type": "text", "text": json.dumps(PAYLOAD)}})
    with patch("sandbox.writing_model._opencode.resolve_opencode_binary", return_value="opencode"), \
         patch("sandbox.writing_model._opencode.subprocess.run",
               return_value=SimpleNamespace(returncode=0, stdout=output, stderr="")) as run:
        text = _opencode.run_opencode("opencode/free-model", "prompt")
    assert json.loads(text) == PAYLOAD
    assert run.call_args.args[0][-3:-1] == ["-m", "opencode/free-model"]
    env = run.call_args.kwargs["env"]
    assert "GH_TOKEN" not in env and "OPENCODE_API_KEY" not in env
    assert "OPENCODE_GO_API_KEY" not in env
    config = json.loads(env["OPENCODE_CONFIG_CONTENT"])
    assert "provider" not in config
    assert config["permissions"] == [
        {"action": "*", "resource": "*", "effect": "deny"}]
    assert run.call_args.kwargs["cwd"] == env["HOME"]


def test_opencode_go_runs_with_the_saved_key_under_a_lease_and_passes_the_effort_variant(store, monkeypatch):
    store.save_agent_config({"writing_model": {"selected": "opencode-go-deepseek", "effort": "max"}})
    signs, _ = sign_in(store, "opencode", OPENCODE_FILES, name="OpenCode")
    monkeypatch.setenv("GH_TOKEN", "private-github-token")
    output = json.dumps({"type": "text", "part": {"type": "text", "text": json.dumps(PAYLOAD)}})
    with patch("sandbox.writing_model._opencode.resolve_opencode_binary", return_value="opencode"), \
         patch("sandbox.writing_model._opencode.subprocess.run",
               return_value=SimpleNamespace(returncode=0, stdout=output, stderr="")) as run:
        payload, label = run_writing_json("prompt", store=store)
    assert payload == PAYLOAD and "DeepSeek" in label
    assert run.call_args.args[0][-3:-1] == ["-m", "opencode-go/deepseek-v4.1-flash#max"]
    env = run.call_args.kwargs["env"]
    assert env["OPENCODE_GO_API_KEY"] == "sk-go-secret"
    assert "GH_TOKEN" not in env
    assert json.loads(env["OPENCODE_CONFIG_CONTENT"])["provider"] == {
        "opencode-go": {"env": ["{env:OPENCODE_GO_API_KEY}"]}}
    assert leases_of(signs, "opencode") == []


def test_opencode_go_without_a_sign_in_is_actionable(store, monkeypatch):
    choose(store, "opencode-go-deepseek")
    run = MagicMock()
    monkeypatch.setattr(_run, "run_opencode", run)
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
