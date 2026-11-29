"""Owner state for claims whose sandbox is missing: still reserving, or stale and safe to clear."""

from datetime import datetime, timedelta, timezone
import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import modal
import pytest

from sandbox import claude_profiles, codex_profiles
from sandbox._provider_profiles import RESERVATION_GRACE

MISSING = modal.exception.NotFoundError("missing")
PROVIDERS = [claude_profiles, codex_profiles]


def owner_volume(**record):
    volume = MagicMock()
    volume.read_file.return_value = [json.dumps({"name": "ghost", "app": "repo", "id": None, **record}).encode()]
    return volume


def reserved(minutes_ago):
    return (datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)).isoformat()


def test_a_reservation_is_protected_for_five_minutes():
    assert RESERVATION_GRACE == timedelta(minutes=5)


@pytest.mark.parametrize("module", PROVIDERS)
@pytest.mark.parametrize(
    "record, state",
    [
        ({"reserved_at": reserved(1)}, "reserving"),
        ({"reserved_at": reserved(4)}, "reserving"),
        ({"reserved_at": reserved(6)}, "stale"),
        ({}, "stale"),
        ({"id": "sb-gone", "reserved_at": reserved(1)}, "stale"),
        ({"reserved_at": reserved(-10)}, "reserving"),
    ],
    ids=["new", "just-inside-grace", "just-past-grace", "legacy-without-stamp", "recorded-id-no-longer-exists",
         "stamped-in-the-future-by-clock-skew"],
)
def test_missing_sandbox_is_reserving_or_stale(module, record, state):
    with patch("modal.Sandbox.from_name", side_effect=MISSING), patch("modal.Sandbox.from_id", side_effect=MISSING):
        assert module._owner_state(owner_volume(**record), None) == (state, "ghost")


@pytest.mark.parametrize("module", PROVIDERS)
def test_unverifiable_sandbox_stays_unknown_not_stale(module):
    with patch("modal.Sandbox.from_name", side_effect=modal.exception.Error("offline")):
        assert module._owner_state(owner_volume(reserved_at=reserved(60)), None) == ("unknown", "ghost")


class ProfileVolume:
    def __init__(self, record=None):
        self.object_id = "vo-1"
        self.files = {"/owner.json": json.dumps(record).encode()} if record else {}

    def hydrate(self):
        pass

    def listdir(self, path):
        raise FileNotFoundError(path)

    def read_file(self, path):
        if path not in self.files:
            raise FileNotFoundError(path)
        return [self.files[path]]


@pytest.mark.parametrize("module", PROVIDERS)
def test_profile_status_reports_when_a_reserving_claim_can_be_cleared(module):
    stamp = reserved(2)
    volumes = {"a": ProfileVolume({"name": "ghost", "app": "repo", "id": None, "reserved_at": stamp})}
    with (
        patch("modal.Volume.from_name", side_effect=lambda name, **_: volumes.get(name[-1], ProfileVolume())),
        patch("modal.Sandbox.from_name", side_effect=MISSING),
    ):
        profiles = {p.label: p.status() for p in module.list_profiles("pool", None)}
    expected = (datetime.fromisoformat(stamp) + RESERVATION_GRACE).isoformat()
    assert profiles["A"]["state"] == "reserving"
    assert profiles["A"]["sandbox"] == "ghost"
    assert profiles["A"]["clearable_at"] == expected
    assert profiles["B"]["state"] == "available"
    assert profiles["B"]["clearable_at"] is None


@pytest.mark.parametrize("module", PROVIDERS)
def test_stale_claim_has_no_clearable_time(module):
    volumes = {"a": ProfileVolume({"name": "ghost", "app": "repo", "id": None, "reserved_at": reserved(30)})}
    with (
        patch("modal.Volume.from_name", side_effect=lambda name, **_: volumes.get(name[-1], ProfileVolume())),
        patch("modal.Sandbox.from_name", side_effect=MISSING),
    ):
        status = module.list_profiles("pool", None)[0].status()
    assert (status["state"], status["clearable_at"]) == ("stale", None)
