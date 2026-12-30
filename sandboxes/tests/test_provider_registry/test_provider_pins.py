"""Provider behavior the registry does not derive: credential files, sharing, drivers, and images."""

from typing import get_args

import pytest

from sandbox.providers import sharing_of, sign_in_blob_names
from sandbox.quotas._models import ProfileResult
from sandbox.quotas._policy import PingSettings
from sandbox.sign_ins import SignIns

pytestmark = pytest.mark.slow_sandbox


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


def test_modal_launch_provider_order_starts_with_the_exclusive_providers():
    """The Modal launch's report order, pinned: Codex, Claude, then the shared Providers."""
    from sandbox.modal_signins import PROVIDER_IDS

    assert PROVIDER_IDS == ("codex", "claude", "antigravity", "opencode")


def test_quota_provider_order_and_ping_fields():
    assert list(PingSettings.model_fields) == ["antigravity", "codex", "claude", "opencode"]
    assert get_args(ProfileResult.model_fields["provider"].annotation) == ("antigravity", "codex", "claude", "opencode")
