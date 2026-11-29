"""A launch that dies before its sandbox exists gives its Claude and Codex profile reservations back."""

from datetime import datetime, timedelta, timezone
import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import modal
import pytest

from sandbox import claude_profiles, codex_profiles
from sandbox._provider_profiles import record_owners, release_failed_launch
from sandbox.core import LaunchRequest
from sandbox.launcher import SandboxLauncher

OWNER = "/owner.json"
PROVIDERS = [("claude", claude_profiles), ("codex", codex_profiles)]
MISSING = modal.exception.NotFoundError("missing")


class Volume:
    def __init__(self, record=None, object_id="vo-1"):
        self.object_id = object_id
        self.files = {OWNER: json.dumps(record).encode()} if record else {}

    def hydrate(self):
        pass

    def read_file(self, path):
        if path not in self.files:
            raise FileNotFoundError(path)
        return [self.files[path]]

    def remove_file(self, path, recursive=False):
        del self.files[path]


def reservation(name="repo-1"):
    return {"name": name, "app": "repo", "id": None, "reserved_at": datetime.now(timezone.utc).isoformat()}


def created_sandbox(provider, name):
    sandbox = MagicMock()
    sandbox.get_tags.return_value = {f"{provider}_attempt": name}
    sandbox.poll.return_value = None
    return sandbox


@pytest.mark.parametrize("provider, module", PROVIDERS)
def test_failed_launch_frees_its_brand_new_reservation_at_once(provider, module):
    volume = Volume(reservation())
    profile = module.Profile("A", volume, False, "in use", "repo-1")
    log = MagicMock()
    with patch("modal.Sandbox.from_name", side_effect=MISSING):
        release_failed_launch((("Provider", profile),), "repo-1", log)
    assert OWNER not in volume.files
    assert "Released Provider profile A" in log.call_args.args[0]


@pytest.mark.parametrize("provider, module", PROVIDERS)
def test_rollback_ignores_clock_skew_that_stamps_the_reservation_in_the_future(provider, module):
    record = {**reservation(), "reserved_at": (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat()}
    volume = Volume(record)
    profile = module.Profile("A", volume, False, "in use", "repo-1")
    with patch("modal.Sandbox.from_name", side_effect=MISSING):
        release_failed_launch((("Provider", profile),), "repo-1", MagicMock())
    assert OWNER not in volume.files


@pytest.mark.parametrize("provider, module", PROVIDERS)
def test_rollback_keeps_the_claim_when_the_sandbox_was_created_anyway(provider, module):
    volume = Volume(reservation())
    profile = module.Profile("A", volume, False, "in use", "repo-1")
    log = MagicMock()
    with patch("modal.Sandbox.from_name", return_value=created_sandbox(provider, "repo-1")):
        release_failed_launch((("Provider", profile),), "repo-1", log)
    assert OWNER in volume.files
    assert "Kept the Provider profile A claim (in_use)" in log.call_args.args[0]


@pytest.mark.parametrize("provider, module", PROVIDERS)
def test_rollback_never_touches_another_launchs_claim(provider, module):
    volume = Volume(reservation("someone-elses-sandbox"))
    profile = module.Profile("A", volume, False, "in use", "repo-1")
    with patch("modal.Sandbox.from_name") as lookup:
        release_failed_launch((("Provider", profile),), "repo-1", MagicMock())
    lookup.assert_not_called()
    assert OWNER in volume.files


@pytest.mark.parametrize("provider, module", PROVIDERS)
def test_rollback_keeps_the_claim_when_modal_cannot_be_verified(provider, module):
    volume = Volume(reservation())
    profile = module.Profile("A", volume, False, "in use", "repo-1")
    with patch("modal.Sandbox.from_name", side_effect=modal.exception.Error("offline")):
        release_failed_launch((("Provider", profile),), "repo-1", MagicMock())
    assert OWNER in volume.files


def test_rollback_never_raises_and_skips_profiles_that_were_not_reserved():
    broken = MagicMock()
    broken.release.side_effect = ValueError("boom")
    release_failed_launch((("Codex", None), ("Claude", broken)), "repo-1", MagicMock())
    broken.release.assert_called_once_with("repo-1")


def test_unsaved_owner_id_is_logged_and_left_reconcilable_by_name():
    profile = MagicMock()
    profile.record.side_effect = modal.exception.Error("volume busy")
    log = MagicMock()
    record_owners((("Codex", None), ("Claude", profile)), "repo-1", "repo", "sb-1", log)
    profile.record.assert_called_once_with("repo-1", "repo", "sb-1")
    assert "Could not save Claude owner ID" in log.call_args.args[0]


@pytest.mark.parametrize("provider, module", PROVIDERS)
@pytest.mark.parametrize(
    "selected, volume_id, message",
    [
        ({"prefix": "pool"}, "vo-other", "different Modal workspace"),
        ({"prefix": "other-pool"}, "vo-1", "prefix differs"),
    ],
)
def test_prepare_profile_releases_its_reservation_when_the_selection_cannot_be_trusted(
    provider, module, selected, volume_id, message,
):
    volume = Volume(reservation(), object_id=volume_id)
    chosen = {"label": "A", "environment": "main", "volume_id": "vo-1", **selected}
    tags = {"instance_name": "repo-1", "app_name": "repo"}
    config = {f"{provider.upper()}_PROFILE_VOLUME_PREFIX": "pool"}
    with (
        patch(f"sandbox.{provider}_login._launcher.reserve_sandbox", return_value=chosen),
        patch("modal.Volume.from_name", return_value=volume),
        patch("modal.Sandbox.from_name", side_effect=MISSING),
        pytest.raises(RuntimeError, match=message),
    ):
        module.prepare_profile(config, SimpleNamespace(testing=False, profile=None), None, {}, {}, tags)
    assert OWNER not in volume.files


def _reserved_profile(label):
    profile = MagicMock()
    profile.label = label
    profile.release.return_value = ("cleared", "box")
    return profile


def _launcher():
    return SandboxLauncher(build_image_fn=MagicMock(), load_pubkey_fn=MagicMock(return_value="key"))


@patch("modal.App.lookup")
def test_launcher_releases_every_reservation_when_sandbox_creation_fails(_lookup):
    codex, claude = _reserved_profile("A"), _reserved_profile("C")
    with (
        patch("sandbox.launcher.prepare_profile", return_value=codex),
        patch("sandbox.launcher.prepare_claude_profile", return_value=claude),
        patch("modal.Sandbox.create", side_effect=RuntimeError("scheduling failed")),
        pytest.raises(RuntimeError, match="scheduling failed"),
    ):
        _launcher().launch(LaunchRequest(name="box", t3=True))
    sandbox_name = codex.release.call_args.args[0]
    claude.release.assert_called_once_with(sandbox_name)
    codex.record.assert_not_called()


@patch("modal.App.lookup")
def test_launcher_releases_codex_when_the_claude_reservation_cannot_be_prepared(_lookup):
    codex = _reserved_profile("A")
    with (
        patch("sandbox.launcher.prepare_profile", return_value=codex),
        patch("sandbox.launcher.prepare_claude_profile", side_effect=RuntimeError("workspace differs")),
        patch("modal.Sandbox.create") as create,
        pytest.raises(RuntimeError, match="workspace differs"),
    ):
        _launcher().launch(LaunchRequest(name="box", t3=True))
    codex.release.assert_called_once()
    create.assert_not_called()


@patch("modal.App.lookup")
def test_launcher_records_the_sandbox_id_and_keeps_reservations_on_success(_lookup):
    codex, claude = _reserved_profile("A"), _reserved_profile("C")
    sandbox = MagicMock(object_id="sb-1")
    sandbox.poll.return_value = None
    sandbox.tunnels.return_value = {}
    with (
        patch("sandbox.launcher.prepare_profile", return_value=codex),
        patch("sandbox.launcher.prepare_claude_profile", return_value=claude),
        patch("modal.Sandbox.create", return_value=sandbox),
    ):
        running = _launcher().launch(LaunchRequest(name="box", t3=True))
    for profile in (codex, claude):
        profile.record.assert_called_once_with(running.sandbox_name, running.app_name, "sb-1")
        profile.release.assert_not_called()
