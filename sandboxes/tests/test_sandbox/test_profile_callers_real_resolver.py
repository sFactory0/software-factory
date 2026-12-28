"""Launch, billing and T3 Connect callers drive the real profile resolver (ADR 0045 amendment 2026-12-27).

The resolver in sandbox.profiles is the real one, reading a temporary configuration file. The Modal SDK seams are
patched: Client.from_env and Client.from_credentials (fixture), App.lookup, Sandbox.create, Sandbox.from_id and
Workspace.from_context (per test). The CLI-route test also patches the SSH public-key loader, sandbox.launcher
.load_ssh_pub_key, which is not a Modal seam. The launcher tests inject their own image and public-key callables.
"""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi import HTTPException
import modal
import pytest

from sandbox import _outcomes, billing
from sandbox.core import LaunchRequest
from sandbox.launcher import SandboxLauncher
from sandbox.lifecycle import get_sandboxes
from sandbox.profiles import ProfileConfigError, get_client_for_profile
from sandbox.t3_connect._sandbox import SandboxAdapter

pytestmark = pytest.mark.slow_sandbox

ENVIRONMENT_CLIENT = object()
WORK_TOKENS = '[{"name": "work", "token_id": "ak-work", "token_secret": "as-work"}]'


@pytest.fixture
def modal_env(monkeypatch, tmp_path):
    """Isolates the configuration: no ambient profile, a temporary configuration file, and recorded SDK seams."""
    monkeypatch.setenv("FACTORY_BACKEND_LOCAL", "0")
    monkeypatch.delenv("MODAL_PROFILE", raising=False)
    monkeypatch.delenv("MODAL_TOKEN_ID", raising=False)
    monkeypatch.delenv("MODAL_TOKEN_SECRET", raising=False)
    monkeypatch.setenv("MODAL_TOKENS", "")
    config = tmp_path / ".modal.toml"
    monkeypatch.setenv("MODAL_CONFIG_PATH", str(config))
    from_env = MagicMock(name="from_env", return_value=ENVIRONMENT_CLIENT)
    from_credentials = MagicMock(name="from_credentials", side_effect=lambda token_id, token_secret: object())
    monkeypatch.setattr(modal.Client, "from_env", from_env)
    monkeypatch.setattr(modal.Client, "from_credentials", from_credentials)
    billing._PROFILE_WORKSPACES.clear()
    billing._LAST_GOOD.clear()
    return SimpleNamespace(config=config, from_env=from_env, from_credentials=from_credentials)


def _launcher() -> SandboxLauncher:
    return SandboxLauncher(
        build_image_fn=MagicMock(),
        load_pubkey_fn=MagicMock(return_value="key"),
        repo_root=Path("/nonexistent"),
    )


def test_launch_with_a_named_unknown_profile_raises_before_any_sandbox(modal_env, monkeypatch):
    monkeypatch.setenv("MODAL_TOKENS", WORK_TOKENS)
    with patch("modal.App.lookup") as lookup, patch("modal.Sandbox.create") as create:
        with pytest.raises(ProfileConfigError, match="profile 'ghost' is not configured"):
            _launcher().launch(LaunchRequest(name="modal-app", profile="ghost"))

    lookup.assert_not_called()
    create.assert_not_called()
    modal_env.from_env.assert_not_called()


def test_launch_with_a_named_credential_less_profile_raises_and_never_uses_the_environment(modal_env):
    modal_env.config.write_text('[legacy]\ntoken_id = "ak-legacy"\n', encoding="utf-8")
    with patch("modal.App.lookup") as lookup, patch("modal.Sandbox.create") as create:
        with pytest.raises(ProfileConfigError, match="profile 'legacy' has no token credentials"):
            _launcher().launch(LaunchRequest(name="modal-app", profile="legacy"))

    lookup.assert_not_called()
    create.assert_not_called()
    modal_env.from_env.assert_not_called()
    modal_env.from_credentials.assert_not_called()


def test_launch_with_no_configured_profile_uses_the_environment_client(modal_env):
    sandbox = MagicMock(object_id="sb-env", poll=MagicMock(return_value=None), tunnels=MagicMock(return_value={}))
    with patch("modal.App.lookup") as lookup, patch("modal.Sandbox.create", return_value=sandbox) as create:
        _launcher().launch(LaunchRequest(name="modal-app"))

    # Unnamed: the App is looked up through the SDK's own environment client, which carries no client argument.
    assert "client" not in lookup.call_args.kwargs
    create.assert_called_once()
    modal_env.from_credentials.assert_not_called()


def test_profile_route_is_a_400_and_cli_route_reaches_the_launcher_as_a_500(modal_env):
    req = LaunchRequest(name="modal-app", profile="ghost")
    with patch("sandbox.launcher.load_ssh_pub_key", return_value="ssh-rsa dummy"), \
            patch("modal.App.lookup") as lookup, patch("modal.Sandbox.create") as create:
        with pytest.raises(HTTPException) as web:
            _outcomes.launch(req, profile="ghost", origin="sandboxes")
        with pytest.raises(HTTPException) as cli:
            _outcomes.launch(req, origin="cli")

    assert web.value.status_code == 400
    assert "profile 'ghost' is not configured" in web.value.detail
    assert cli.value.status_code == 500
    assert "profile 'ghost' is not configured" in cli.value.detail
    lookup.assert_not_called()
    create.assert_not_called()


def test_billing_resolver_with_a_named_unknown_profile_reads_nothing(modal_env):
    name, workspace, error = billing._resolve("ghost", True)

    assert (name, workspace) == ("", None)
    assert error == billing._READ_ERROR
    modal_env.from_env.assert_not_called()
    modal_env.from_credentials.assert_not_called()


def test_billing_resolver_with_a_named_credential_less_profile_reads_nothing(modal_env):
    modal_env.config.write_text('[legacy]\ntoken_id = "ak-legacy"\n', encoding="utf-8")

    name, workspace, error = billing._resolve("legacy", True)

    assert (name, workspace) == ("", None)
    assert error == billing._READ_ERROR
    modal_env.from_env.assert_not_called()
    modal_env.from_credentials.assert_not_called()


def test_billing_resolver_for_the_unnamed_target_uses_the_environment_client_when_no_profile_is_configured(modal_env):
    workspace = SimpleNamespace(name="env-workspace", hydrate=MagicMock())
    with patch("modal.Workspace.from_context", side_effect=lambda *, client: workspace) as from_context:
        name, resolved, error = billing._resolve("default", False)

    assert (name, resolved, error) == ("env-workspace", workspace, None)
    from_context.assert_called_once_with(client=ENVIRONMENT_CLIENT)
    modal_env.from_env.assert_called_once()
    modal_env.from_credentials.assert_not_called()


def test_billing_summary_rejects_a_named_unknown_profile_before_reading(modal_env):
    with pytest.raises(HTTPException) as caught:
        billing.get_billing_summary("ghost")

    assert caught.value.status_code == 400
    modal_env.from_env.assert_not_called()
    modal_env.from_credentials.assert_not_called()


def test_billing_resolver_for_the_unnamed_target_reads_nothing_when_its_active_profile_has_no_credentials(modal_env):
    modal_env.config.write_text('[legacy]\ntoken_id = "ak-legacy"\nactive = true\n', encoding="utf-8")

    name, workspace, error = billing._resolve("legacy", False)

    assert (name, workspace) == ("", None)
    assert error == billing._READ_ERROR
    modal_env.from_env.assert_not_called()
    modal_env.from_credentials.assert_not_called()


def test_listing_for_the_unnamed_target_names_an_unusable_active_profile_and_shows_no_environment_rows(modal_env):
    modal_env.config.write_text('[legacy]\ntoken_id = "ak-legacy"\nactive = true\n', encoding="utf-8")
    failures = []

    rows = get_sandboxes(profile=None, lookup_failures=failures)

    assert rows == []
    assert failures == [
        {"profile": "legacy", "step": "client creation", "error": "profile 'legacy' has no token credentials"},
    ]
    modal_env.from_env.assert_not_called()


def test_default_label_with_no_configured_profile_uses_the_environment_client(modal_env):
    assert get_client_for_profile("default") is ENVIRONMENT_CLIENT
    modal_env.from_credentials.assert_not_called()


def test_t3_connect_lookup_of_the_default_label_uses_the_environment_client_when_no_profile_is_configured(modal_env):
    sandbox = MagicMock(name="sandbox")
    with patch("modal.Sandbox.from_id", return_value=sandbox) as from_id:
        found, profile = SandboxAdapter._lookup("sb-default", "default")

    assert (found, profile) == (sandbox, "default")
    assert from_id.call_args.kwargs["client"] is ENVIRONMENT_CLIENT
    modal_env.from_credentials.assert_not_called()


def test_default_label_with_a_configured_profile_stays_a_named_profile(modal_env):
    modal_env.config.write_text('[work]\ntoken_id = "ak-work"\ntoken_secret = "as-work"\n', encoding="utf-8")
    with pytest.raises(ProfileConfigError, match="profile 'default' is not configured"):
        get_client_for_profile("default")

    modal_env.from_env.assert_not_called()


def test_t3_connect_legacy_default_link_uses_the_configured_profile(modal_env):
    modal_env.config.write_text('[work]\ntoken_id = "ak-work"\ntoken_secret = "as-work"\n', encoding="utf-8")
    sandbox = MagicMock(name="sandbox")
    sandbox.poll.return_value = None
    proc = MagicMock(name="proc")
    proc.stdout.read.return_value = '{"environment_id": "env-1", "port": 4100, "name": "demo"}'
    proc.wait.return_value = 0
    sandbox.exec.return_value = proc
    with patch("modal.Sandbox.from_id", return_value=sandbox) as from_id:
        details = SandboxAdapter().describe("sb-legacy", "default")

    assert details["profile"] == "work"
    assert from_id.call_args.kwargs["client"] is not ENVIRONMENT_CLIENT
    modal_env.from_credentials.assert_called_once_with("ak-work", "as-work")
    modal_env.from_env.assert_not_called()
