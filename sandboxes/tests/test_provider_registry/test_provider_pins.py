"""Provider behavior the registry does not derive: credential files, sharing, drivers, and images."""

from types import SimpleNamespace
from typing import get_args

import pytest

from sandbox.automation_runtime import _credentials, _images
from sandbox.providers import sharing_of, sign_in_blob_names
from sandbox.quotas._models import ProfileResult
from sandbox.quotas._policy import PingSettings
from sandbox.sign_ins import SignIns


def test_credential_files_for_exclusive_sign_ins_come_from_the_registry():
    assert {provider: set(sign_in_blob_names(provider)) for provider in ("codex", "claude")} == {
        "codex": {"auth.json"},
        "claude": {".credentials.json", ".claude.json"},
    }


def test_sharing_is_declared_per_provider_in_the_registry():
    assert {provider: sharing_of(provider) for provider in ("codex", "claude", "antigravity", "opencode")} == {
        "codex": "exclusive",
        "claude": "exclusive",
        "antigravity": "shared",
        "opencode": "shared",
    }


def test_a_save_accepts_exactly_the_provider_files(tmp_path):
    signs = SignIns(str(tmp_path / "factory.db"))
    sign_in_id = signs.create_account("codex", "Work")["sign_ins"][0]["id"]
    attempt = signs.begin_login(sign_in_id)
    signs.publish_login(sign_in_id, attempt["id"], {"auth.json": b'{"tokens":{}}'},
                        "user@example.test", "user@example.test")
    lease = signs.lease("codex", consumer_kind="host_refresh", consumer_label="refresh",
                        selection=sign_in_id, ttl_seconds=60)
    lease.save({"auth.json": b'{"tokens":{}}'})
    with pytest.raises(ValueError, match="^Credential files do not match provider$"):
        lease.save({"auth.json": b'{"tokens":{}}', "extra.json": b"{}"})
    lease.release()


def test_only_an_unknown_provider_is_refused_by_the_sign_in_store(tmp_path):
    signs = SignIns(str(tmp_path / "factory.db"))
    with pytest.raises(ValueError, match="^Unsupported Provider$"):
        signs.create_account("gemini", "Work")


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


def test_launch_claims_visit_the_codex_then_claude_first(monkeypatch):
    """The launch's claim order, pinned: the exclusive Sign-ins first (codex, then claude), shared ones after."""
    from sandbox.sign_in_volumes._claim import PROVIDERS

    assert PROVIDERS[:2] == ("codex", "claude")


def test_modal_usage_reads_held_working_copies_from_the_store_only(monkeypatch):
    """The modal usage asks the Factory Host which working copies a profile holds, and never reads a Modal Volume."""
    from sandbox import sign_in_volumes
    from sandbox.host_config import _modal_usage

    calls = []
    monkeypatch.setattr(sign_in_volumes, "held_for_profile",
                        lambda database, profile: calls.append((database, profile)) or ["Codex Sign-in working copy A held by sandbox-1"])
    store = SimpleNamespace(database="factory-host-database")
    assert _modal_usage.ModalProbe().held_claims(store, "main") == ["Codex Sign-in working copy A held by sandbox-1"]
    assert calls == [("factory-host-database", "main")]


def test_quota_provider_order_and_ping_fields():
    assert list(PingSettings.model_fields) == ["antigravity", "codex", "claude", "opencode"]
    assert get_args(ProfileResult.model_fields["provider"].annotation) == ("antigravity", "codex", "claude", "opencode")
