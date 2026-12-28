"""Explicit Modal Apps refresh: one apps.list per Profile, cached App.info, fixed errors, prior snapshot kept."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from sandbox.modal_apps import CONFIG_ERROR, DATASET, FETCH_ERROR, ModalAppsError, ModalAppsService, scope_for

from .support import FakeApp, FakeClient, PROFILES, save_snapshot, store, utc

pytestmark = pytest.mark.slow_sandbox


def test_refresh_lists_each_profile_once_with_environment_from_name_and_cached_info(tmp_path):
    created = utc(1)
    deployed = utc(2)
    apps_a = [
        FakeApp("ap-a1", name="billing", state="deployed", created_at=created, deployed_at=deployed, functions=2, servers=1),
        FakeApp("ap-a2", name="", description="Fallback description", state="ephemeral", created_at=created, deployed_at=None, functions=0, servers=0),
    ]
    apps_b = [FakeApp("ap-b1", name="", description="", state="stopped", created_at=None, deployed_at=None, functions=1, servers=0)]
    environment_calls: list[tuple[str, str]] = []

    def from_name(name, *, client):
        environment_calls.append((name, client.name))
        env = MagicMock()
        env.apps.list.return_value = apps_a if name == "main" else apps_b
        return env

    clients: list[str] = []

    def client_for(profile: str):
        clients.append(profile)
        return FakeClient(profile)

    times = iter(["2026-12-27T10:00:00+00:00", "2026-12-27T10:00:01+00:00"])
    service = ModalAppsService(
        store(tmp_path),
        profiles=lambda: PROFILES,
        client_for_profile=client_for,
        clock=lambda: next(times),
    )

    with patch("modal.Environment.from_name", side_effect=from_name), \
            patch("modal.Sandbox.list", side_effect=AssertionError("refresh must not list Sandboxes")):
        view = service.refresh()

    assert clients == ["alpha", "beta"]
    assert environment_calls == [("main", "alpha"), ("dev", "beta")]
    assert [app.info_calls for app in apps_a + apps_b] == [[((), {})]] * 3
    assert view["groups"][0] == {
        "profile": "alpha",
        "environment": "main",
        "available": True,
        "apps": [
            {
                "app_id": "ap-a1",
                "name": "billing",
                "state": "deployed",
                "created_at": "2026-12-27T01:00:00+00:00",
                "deployed_at": "2026-12-27T02:00:00+00:00",
                "functions_count": 2,
                "servers_count": 1,
                "error": None,
            },
            {
                "app_id": "ap-a2",
                "name": "Fallback description",
                "state": "ephemeral",
                "created_at": "2026-12-27T01:00:00+00:00",
                "deployed_at": None,
                "functions_count": 0,
                "servers_count": 0,
                "error": None,
            },
        ],
        "refreshed_at": "2026-12-27T10:00:00+00:00",
        "attempted_at": "2026-12-27T10:00:00+00:00",
        "error": None,
    }
    assert view["groups"][1]["apps"][0]["name"] == "ap-b1"
    assert view["groups"][1]["apps"][0]["deployed_at"] is None
    assert view["groups"][1]["refreshed_at"] == "2026-12-27T10:00:01+00:00"


def test_refresh_failed_profile_preserves_prior_payload_timestamp_and_other_profiles_continue(tmp_path):
    snapshots = store(tmp_path)
    saved = save_snapshot(snapshots, "alpha", "main", [{"app_id": "ap-old", "name": "old"}], "2026-12-27T09:00:00+00:00")
    calls = {"alpha": 0, "beta": 0}

    def from_name(name, *, client):
        calls[client.name] += 1
        if client.name == "alpha":
            raise RuntimeError("token as-secret raw provider error")
        env = MagicMock()
        env.apps.list.return_value = [FakeApp("ap-new", name="new", created_at=utc(1))]
        return env

    times = iter(["2026-12-27T10:00:00+00:00", "2026-12-27T10:00:01+00:00"])
    service = ModalAppsService(
        snapshots,
        profiles=lambda: PROFILES,
        client_for_profile=lambda profile: FakeClient(profile),
        clock=lambda: next(times),
    )
    with patch("modal.Environment.from_name", side_effect=from_name), \
            patch("modal.Sandbox.list", side_effect=AssertionError("no Sandbox listing")):
        view = service.refresh()

    alpha, beta = view["groups"]
    assert calls == {"alpha": 1, "beta": 1}
    assert alpha["available"] is True
    assert alpha["apps"] == saved["payload"]["apps"]
    assert alpha["refreshed_at"] == "2026-12-27T09:00:00+00:00"
    assert alpha["attempted_at"] == "2026-12-27T10:00:00+00:00"
    assert alpha["error"] == FETCH_ERROR
    assert "as-secret" not in str(alpha) and "raw provider" not in str(alpha)
    stored = snapshots.read(DATASET, scope_for("alpha", "main"))
    assert stored["payload"] == saved["payload"]
    assert stored["refreshed_at"] == "2026-12-27T09:00:00+00:00"
    assert stored["attempted_at"] == "2026-12-27T10:00:00+00:00"
    assert stored["error"] == FETCH_ERROR
    assert beta["available"] is True
    assert [app["app_id"] for app in beta["apps"]] == ["ap-new"]
    assert beta["refreshed_at"] == "2026-12-27T10:00:01+00:00"
    assert beta["error"] is None


def test_first_failed_refresh_reports_fixed_error_without_inventing_an_empty_snapshot(tmp_path):
    service = ModalAppsService(
        store(tmp_path),
        profiles=lambda: {"alpha": {"environment": "main"}},
        client_for_profile=lambda profile: FakeClient(profile),
        list_apps=lambda environment, client: (_ for _ in ()).throw(RuntimeError("as-secret")),
        clock=lambda: "2026-12-27T10:00:00+00:00",
    )

    group = service.refresh()["groups"][0]

    assert group == {
        "profile": "alpha",
        "environment": "main",
        "available": False,
        "apps": [],
        "refreshed_at": None,
        "attempted_at": "2026-12-27T10:00:00+00:00",
        "error": FETCH_ERROR,
    }
    assert "as-secret" not in str(group)


def test_refresh_client_creation_failure_is_wrapped_with_fixed_error_per_profile(tmp_path):
    def client_for(profile):
        if profile == "alpha":
            raise RuntimeError("profile alpha has no token credentials: as-secret")
        return FakeClient(profile)

    service = ModalAppsService(
        store(tmp_path),
        profiles=lambda: PROFILES,
        client_for_profile=client_for,
        list_apps=lambda environment, client: [FakeApp("ap-b")],
        clock=lambda: "2026-12-27T10:00:00+00:00",
    )

    groups = service.refresh()["groups"]

    assert groups[0]["error"] == FETCH_ERROR
    assert groups[0]["available"] is False
    assert "as-secret" not in str(groups[0])
    assert groups[1]["available"] is True and groups[1]["error"] is None


def test_refresh_unreadable_config_is_fixed_503_without_modal_calls(tmp_path):
    def broken():
        raise RuntimeError("secret as-token")

    calls = []

    def client_for(profile):
        calls.append(profile)
        return FakeClient(profile)

    service = ModalAppsService(store(tmp_path), profiles=broken, client_for_profile=client_for)

    with pytest.raises(ModalAppsError) as caught:
        service.refresh()

    assert caught.value.status == 503
    assert str(caught.value) == CONFIG_ERROR
    assert calls == []


def test_refresh_empty_config_returns_no_groups_and_makes_zero_modal_calls(tmp_path):
    calls = []
    service = ModalAppsService(
        store(tmp_path),
        profiles=lambda: {},
        client_for_profile=lambda profile: calls.append(profile),
        list_apps=lambda environment, client: calls.append(environment),
        clock=lambda: "2026-12-27T10:00:00+00:00",
    )

    assert service.refresh() == {"groups": []}
    assert calls == []


def test_refresh_uses_main_environment_when_config_omits_it(tmp_path):
    seen = []

    def from_name(name, *, client):
        seen.append((name, client))
        env = MagicMock()
        env.apps.list.return_value = []
        return env

    service = ModalAppsService(
        store(tmp_path),
        profiles=lambda: {"work": {"token_id": "ak"}},
        client_for_profile=lambda profile: FakeClient(profile),
        clock=lambda: "2026-12-27T10:00:00+00:00",
    )
    with patch("modal.Environment.from_name", side_effect=from_name):
        group = service.refresh()["groups"][0]

    assert [(name, client.name) for name, client in seen] == [("main", "work")]
    assert group["environment"] == "main"
    assert group["available"] is True and group["apps"] == []
