"""Invalid recorded IDs require a scoped, provider-tagged name lookup before recovery."""

import json
from unittest.mock import MagicMock, patch

import modal
import pytest

from sandbox._provider_profiles import owner_state, release_stale_owner


@pytest.mark.parametrize("provider", ["codex", "claude"])
@pytest.mark.parametrize("lookup_result, state, refresh", [
    ("missing", "stale", "cleared"),
    ("running", "in use", "in_use"),
    ("terminated", "available", "cleared"),
    ("mismatched", "unknown", "unknown"),
    ("offline", "unknown", "unknown"),
])
def test_invalid_id_falls_back_to_verified_sandbox_identity(provider, lookup_result, state, refresh):
    volume = MagicMock()
    volume.read_file.return_value = [json.dumps({
        "name": "fixture", "app": "repo", "id": "sb-unit-test",
    }).encode()]
    sandbox = MagicMock()
    sandbox.get_tags.return_value = {} if lookup_result == "mismatched" else {f"{provider}_attempt": "fixture"}
    sandbox.poll.return_value = None if lookup_result == "running" else 0
    failure = {"missing": modal.exception.NotFoundError("missing"), "offline": modal.exception.Error("offline")}
    with (
        patch("modal.Sandbox.from_id", side_effect=modal.exception.InvalidError("invalid ID")),
        patch("modal.Sandbox.from_name", return_value=sandbox, side_effect=failure.get(lookup_result)) as lookup,
    ):
        options = {"environment": "dev", "provider": provider}
        actual_state, owner = owner_state(volume, "client", "/owner.json", **options)
        assert actual_state == state
        assert owner == (None if state == "available" else "fixture")
        assert release_stale_owner(volume, "client", "/owner.json", **options) == (refresh, "fixture")
    lookup.assert_called_with("repo", "fixture", include_terminated=True, client="client", environment_name="dev")
    if refresh == "cleared":
        volume.remove_file.assert_called_once_with("/owner.json")
    else:
        volume.remove_file.assert_not_called()


@pytest.mark.parametrize("provider", ["codex", "claude"])
def test_id_lookup_failure_does_not_fall_back_or_clear_the_claim(provider):
    volume = MagicMock()
    volume.read_file.return_value = [json.dumps({"name": "fixture", "app": "repo", "id": "sb-id"}).encode()]
    with (
        patch("modal.Sandbox.from_id", side_effect=modal.exception.Error("access unavailable")),
        patch("modal.Sandbox.from_name") as lookup,
    ):
        assert owner_state(volume, None, "/owner.json", provider=provider) == ("unknown", "fixture")
        assert release_stale_owner(volume, None, "/owner.json", provider=provider) == ("unknown", "fixture")
    lookup.assert_not_called()
    volume.remove_file.assert_not_called()
