"""Saved Modal Apps reads never contact Modal and isolate Profile+Environment scopes."""

from __future__ import annotations

from unittest.mock import patch

import pytest

from sandbox.modal_apps import CONFIG_ERROR, DATASET, ModalAppsError, ModalAppsService, scope_for
from sandbox.modal_apps._service import environment_of

from .support import PROFILES, app_row, save_snapshot, store

pytestmark = pytest.mark.slow_sandbox


def configure_calls():
    calls: dict[str, list] = {"client": [], "list": [], "stop": []}

    def client_for(profile: str):
        calls["client"].append(profile)
        raise AssertionError("saved reads must not build a Modal client")

    def list_apps(environment: str, client):
        calls["list"].append((environment, client))
        raise AssertionError("saved reads must not list Modal Apps")

    def stop_app(app_id: str, client):
        calls["stop"].append((app_id, client))
        raise AssertionError("saved reads must not stop Modal Apps")

    return calls, {
        "client_for_profile": client_for,
        "list_apps": list_apps,
        "stop_app": stop_app,
    }


def test_saved_read_returns_configured_groups_in_order_without_modal_calls(tmp_path):
    calls, seams = configure_calls()
    service = ModalAppsService(store(tmp_path), profiles=lambda: PROFILES, **seams)

    view = service.view()

    assert view == {
        "groups": [
            {
                "profile": "alpha",
                "environment": "main",
                "available": False,
                "apps": [],
                "refreshed_at": None,
                "attempted_at": None,
                "error": None,
            },
            {
                "profile": "beta",
                "environment": "dev",
                "available": False,
                "apps": [],
                "refreshed_at": None,
                "attempted_at": None,
                "error": None,
            },
        ]
    }
    assert calls == {"client": [], "list": [], "stop": []}


def test_empty_successful_snapshot_differs_from_not_yet_refreshed(tmp_path):
    snapshots = store(tmp_path)
    save_snapshot(snapshots, "alpha", "main", [])
    _, seams = configure_calls()
    service = ModalAppsService(snapshots, profiles=lambda: PROFILES, **seams)

    groups = {group["profile"]: group for group in service.view()["groups"]}

    assert groups["alpha"]["available"] is True
    assert groups["alpha"]["apps"] == []
    assert groups["alpha"]["refreshed_at"] == "2026-12-27T09:00:00+00:00"
    assert groups["alpha"]["attempted_at"] == "2026-12-27T09:00:00+00:00"
    assert groups["alpha"]["error"] is None
    assert groups["beta"]["available"] is False
    assert groups["beta"]["apps"] == []
    assert groups["beta"]["refreshed_at"] is None


def test_failed_refresh_preserves_saved_apps_with_error_and_attempt_time(tmp_path):
    snapshots = store(tmp_path)
    saved = [app_row("ap-1", "billing")]
    save_snapshot(snapshots, "alpha", "main", saved, "2026-12-27T09:00:00+00:00")
    snapshots.save_failure(DATASET, scope_for("alpha", "main"), "Modal Apps could not be refreshed. Try again.", "2026-12-27T09:05:00+00:00")
    _, seams = configure_calls()
    service = ModalAppsService(snapshots, profiles=lambda: PROFILES, **seams)

    alpha = service.view()["groups"][0]

    assert alpha["available"] is True
    assert alpha["apps"] == saved
    assert alpha["refreshed_at"] == "2026-12-27T09:00:00+00:00"
    assert alpha["attempted_at"] == "2026-12-27T09:05:00+00:00"
    assert alpha["error"] == "Modal Apps could not be refreshed. Try again."


def test_scope_includes_environment_so_reusing_a_profile_name_never_reads_old_values(tmp_path):
    snapshots = store(tmp_path)
    save_snapshot(snapshots, "work", "main", [app_row("ap-main")])
    _, seams = configure_calls()
    moved = {"work": {"token_id": "ak", "token_secret": "as", "environment": "staging"}}
    service = ModalAppsService(snapshots, profiles=lambda: moved, **seams)

    group = service.view()["groups"][0]

    assert group["profile"] == "work"
    assert group["environment"] == "staging"
    assert group["available"] is False
    assert group["apps"] == []


def test_scope_isolates_profiles_with_the_same_environment(tmp_path):
    snapshots = store(tmp_path)
    save_snapshot(snapshots, "alpha", "main", [app_row("ap-alpha")])
    _, seams = configure_calls()
    service = ModalAppsService(snapshots, profiles=lambda: PROFILES, **seams)

    groups = {group["profile"]: group for group in service.view()["groups"]}

    assert [app["app_id"] for app in groups["alpha"]["apps"]] == ["ap-alpha"]
    assert groups["beta"]["apps"] == []


def test_unreadable_config_is_fixed_503_without_raw_text(tmp_path):
    def broken():
        raise RuntimeError("modal.toml token_secret=as-leaked broken")

    service = ModalAppsService(store(tmp_path), profiles=broken)

    with pytest.raises(ModalAppsError) as caught:
        service.view()

    assert caught.value.status == 503
    assert str(caught.value) == CONFIG_ERROR
    assert "leaked" not in str(caught.value)


def test_empty_config_is_an_empty_view_with_zero_modal_calls(tmp_path):
    calls, seams = configure_calls()
    service = ModalAppsService(store(tmp_path), profiles=lambda: {}, **seams)

    assert service.view() == {"groups": []}
    assert calls == {"client": [], "list": [], "stop": []}


def test_environment_defaults_to_main_and_scope_uses_profile_and_environment():
    assert environment_of({"token_id": "ak"}) == "main"
    assert environment_of({"environment": ""}) == "main"
    assert environment_of({"environment": "dev"}) == "dev"
    assert environment_of(None) == "main"
    assert scope_for("work", "dev") == "profile:work|environment:dev"


def test_saved_read_does_not_call_modal_even_when_modal_globals_are_traps(tmp_path):
    _, seams = configure_calls()
    service = ModalAppsService(store(tmp_path), profiles=lambda: PROFILES, **seams)
    with patch("modal.Environment.from_name", side_effect=AssertionError("no Modal call")), \
            patch("modal.Sandbox.list", side_effect=AssertionError("no Modal call")):
        assert len(service.view()["groups"]) == 2
