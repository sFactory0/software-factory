"""Provider behavior the registry does not derive: credential files, host sign-ins, drivers, and images."""

from types import SimpleNamespace
from typing import get_args
from unittest.mock import MagicMock

import pytest

from sandbox.apps._sqlite import SqlStateMixin
from sandbox.automation_runtime import _credentials, _images
from sandbox.host_signins import HostSignInStore
from sandbox.host_signins._service import _Lease
from sandbox.quotas._models import ProfileResult
from sandbox.quotas._policy import PingSettings


def test_credential_files_for_host_sign_ins():
    assert _credentials._FILES == {"codex": {"auth.json"}, "claude": {".credentials.json", ".claude.json"}}


def test_host_sign_in_save_accepts_exactly_the_provider_files(tmp_path):
    store = MagicMock()
    lease = _Lease(store, "sign-in", "token", "codex", "owner", {}, 60)
    lease.save({"auth.json": b"{}"})
    store.save_reserved.assert_called_once()
    with pytest.raises(ValueError, match="^Credential files do not match provider$"):
        lease.save({"auth.json": b"{}", "extra.json": b"{}"})
    claude = _Lease(store, "sign-in", "token", "claude", "owner", {}, 60)
    with pytest.raises(ValueError, match="^Credential files do not match provider$"):
        claude.save({".credentials.json": b"{}"})


def test_host_sign_in_save_has_no_mapping_for_antigravity():
    lease = _Lease(MagicMock(), "sign-in", "token", "antigravity", "owner", {}, 60)
    with pytest.raises(KeyError):
        lease.save({})


def test_host_sign_in_store_refuses_other_providers(tmp_path):
    store = HostSignInStore(str(tmp_path / "host.sqlite"))
    with pytest.raises(ValueError, match="^Unsupported host sign-in provider$"):
        store.create("antigravity", "Work")
    with pytest.raises(ValueError, match="^Unsupported host sign-in provider$"):
        store.create("opencode", "Work")


def test_t3_drivers_and_image_binaries():
    binaries = {
        "codex": "codex",
        "claude": "claude",
        "antigravity": "antigravity",
        "opencode": "opencode",
    }
    assert _credentials._PROVIDER == binaries
    assert _images._PROVIDERS == binaries
    assert _credentials._T3_DRIVER == {
        "codex": "codex",
        "claude": "claudeAgent",
        "antigravity": "antigravity",
        "opencode": "opencode",
    }


def test_disabled_driver_list_and_base_settings_order():
    assert _credentials._DISABLED == ("claudeAgent", "antigravity", "opencode", "cursor", "grok", "fx", "kiro", "muse", "pi")
    settings = _credentials.RuntimeCredentials._base_settings()
    assert list(settings["providerInstances"]) == [*_credentials._DISABLED, "codex"]


def test_image_checker_builds_provider_binaries_in_selection_order_and_rejects_others():
    task = SimpleNamespace(models=[{"provider": "antigravity"}, {"provider": "claude"}, {"provider": "codex"}],
                           required_tools=[])
    assert [name for name, _, _ in _images.ImageChecker._commands(task)] == [
        "t3",
        "antigravity",
        "claude",
        "codex",
    ]
    opencode = SimpleNamespace(models=[{"provider": "opencode"}], required_tools=[])
    assert [name for name, _, _ in _images.ImageChecker._commands(opencode)] == [
        "t3",
        "opencode",
    ]
    unsupported = SimpleNamespace(models=[{"provider": "unknown"}], required_tools=[])
    with pytest.raises(ValueError, match="^unsupported selected provider: 'unknown'$"):
        _images.ImageChecker._commands(unsupported)


def test_launch_claims_visit_the_codex_then_claude_pools(monkeypatch):
    """The launch's old PROVIDERS tuple, pinned by what acquire() does: codex, then claude."""
    from sandbox.profile_pool import _launch

    visited = []
    monkeypatch.setattr(_launch.LaunchClaims, "_acquire", lambda self, adapter: visited.append(adapter.name))
    _launch.LaunchClaims(*([None] * 9)).acquire()
    assert visited == ["codex", "claude"]


def test_modal_usage_checks_the_codex_then_claude_pools(monkeypatch):
    """The modal usage's old CLAIM_PROVIDERS tuple, pinned by which Sign-in pools it inspects, in order."""
    from sandbox import profile_pool, profiles
    from sandbox.host_config import _modal_usage

    monkeypatch.setenv("CODEX_PROFILE_VOLUME_PREFIX", "codex-profiles")
    monkeypatch.setenv("CLAUDE_PROFILE_VOLUME_PREFIX", "claude-profiles")
    monkeypatch.setattr(profiles, "load_profiles_config", lambda: {})
    monkeypatch.setattr(profiles, "get_client_for_profile", lambda name: None)
    inspected = []

    def inspect(adapter, backend, prefix, client, **options):
        inspected.append((adapter.name, prefix))
        return []

    monkeypatch.setattr(profile_pool, "inspect_profiles", inspect)
    _modal_usage.ModalProbe().held_claims(None, "main")
    assert inspected == [("codex", "codex-profiles"), ("claude", "claude-profiles")]


@pytest.mark.parametrize("provider", ["antigravity", "opencode", "unknown"])
def test_profile_store_refuses_providers_without_a_sign_in_pool(provider):
    message = f"^Unsupported profile provider: {provider}$"
    with pytest.raises(ValueError, match=message):
        SqlStateMixin._db_get_profile_record(None, None, "key", provider)
    with pytest.raises(ValueError, match=message):
        SqlStateMixin._db_put_profile_record(None, None, "key", None, provider)
    with pytest.raises(ValueError, match=message):
        SqlStateMixin._db_get_profile_attempt(None, None, "attempt", provider)
    with pytest.raises(ValueError, match=message):
        SqlStateMixin._db_put_profile_attempt(None, None, "attempt", None, provider)


def test_quota_provider_order_and_ping_fields():
    assert list(PingSettings.model_fields) == ["antigravity", "codex", "claude", "opencode"]
    assert get_args(ProfileResult.model_fields["provider"].annotation) == ("antigravity", "codex", "claude", "opencode")
