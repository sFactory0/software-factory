"""Claude profile selection and credential-free status tests."""

import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
import pytest

from sandbox import claude_profiles
from sandbox.web import create_app


def test_prefers_available_saved_profile():
    profiles = [
        claude_profiles.Profile("A", MagicMock(), False, "available", None),
        claude_profiles.Profile("B", MagicMock(), True, "in use", "other-sandbox"),
        claude_profiles.Profile("C", MagicMock(), True, "available", None),
    ]
    with patch.object(claude_profiles, "list_profiles", return_value=profiles):
        assert claude_profiles.select_profile("prefix", None) is profiles[2]


def test_records_owner_before_mounting_only_claude_home():
    volume = MagicMock()
    upload = volume.batch_upload.return_value.__enter__.return_value
    profile = claude_profiles.Profile("A", volume, True, "available", None)
    env, mounts, tags = {}, {}, {"app_name": "repo", "instance_name": "repo-123"}
    profile.attach(env, mounts, tags)

    args = upload.put_file.call_args.args
    record = json.load(args[0])
    assert record.pop("reserved_at")
    assert record == {"name": "repo-123", "app": "repo", "id": None}
    assert args[1] == "/owner.json"
    assert env == {"CLAUDE_CONFIG_DIR": claude_profiles.CLAUDE_HOME, "CLAUDE_PROFILE": "A"}
    volume.with_mount_options.assert_called_once_with(sub_path="/claude-home")
    assert mounts[claude_profiles.CLAUDE_HOME] is volume.with_mount_options.return_value


def test_pending_owner_is_reusable_only_after_matching_sandbox_exits():
    volume = MagicMock()
    volume.read_file.return_value = [b'{"name":"repo-123","app":"repo","id":null}']
    with patch("modal.Sandbox.from_name") as lookup:
        sandbox = lookup.return_value
        sandbox.get_tags.return_value = {}
        sandbox.poll.return_value = 0
        assert claude_profiles._owner_state(volume, None) == ("unknown", "repo-123")

        sandbox.get_tags.return_value = {"claude_attempt": "repo-123"}
        sandbox.poll.return_value = None
        assert claude_profiles._owner_state(volume, None) == ("in use", "repo-123")
        sandbox.poll.return_value = 0
        assert claude_profiles._owner_state(volume, None) == ("available", None)
        assert claude_profiles._owner_state(volume, None, environment="dev") == ("available", None)
        lookup.assert_called_with("repo", "repo-123", include_terminated=True, client=None, environment_name="dev")


def test_profile_status_uses_signed_scope(monkeypatch):
    monkeypatch.setenv("CLAUDE_PROFILE_VOLUME_PREFIX", "claude-profiles")
    monkeypatch.setenv("CLAUDE_STATUS_SECRET", "test-signing-key")
    settings = claude_profiles.status_access(
        "https://factory.example", "test-signing-key", None, True, 60,
    )
    assert settings["CLAUDE_STATUS_URL"].endswith("/api/claude/profiles")
    assert claude_profiles.decode_status_access(settings["CLAUDE_STATUS_TOKEN"], "test-signing-key") == (None, True)
    result = [{"profile": "A", "saved_login": True, "state": "available", "sandbox": None, "role": "sandbox"}]
    with patch.object(claude_profiles, "list_profiles", return_value=[SimpleNamespace(status=lambda: result[0])]) as read:
        with TestClient(create_app()) as client:
            assert client.get(claude_profiles.STATUS_PATH).status_code == 401
            response = client.get(claude_profiles.STATUS_PATH, headers={
                "Authorization": f"Bearer {settings['CLAUDE_STATUS_TOKEN']}",
            })
    assert response.json() == result
    read.assert_called_once_with("test-claude-profiles", None)


def test_empty_created_modal_volume_is_available():
    volume = MagicMock()
    volume.listdir.side_effect = claude_profiles.modal.exception.NotFoundError("missing auth file")
    volume.read_file.side_effect = FileNotFoundError
    with patch("modal.Volume.from_name", return_value=volume):
        profiles = claude_profiles.list_profiles("prefix", create=True)
    assert all(entry.state == "available" and not entry.saved_login for entry in profiles)


def test_reserved_b_is_never_selected_or_attached():
    profiles = [
        claude_profiles.Profile("A", MagicMock(), False, "in use", "a-sandbox"),
        claude_profiles.Profile("B", MagicMock(), True, "available", None),
        claude_profiles.Profile("C", MagicMock(), False, "unknown", None),
    ]
    with patch.object(claude_profiles, "list_profiles", return_value=profiles):
        assert claude_profiles.select_profile("prefix", None) is None
    with pytest.raises(ValueError, match="reserved"):
        profiles[1].attach({}, {}, {"instance_name": "new", "app_name": "repo"})
    profiles[1].volume.batch_upload.assert_not_called()
    assert profiles[1].status()["role"] == "quota refresher"
