"""Stop cleanup: one App.stop per requested App, bounded concurrency, saved snapshot updates, fixed errors."""

from __future__ import annotations

import threading
from unittest.mock import MagicMock, patch

import pytest

from sandbox.modal_apps import (
    CLIENT_ERROR,
    CONFIG_ERROR,
    DATASET,
    STOP_ERROR,
    UNKNOWN_PROFILE_ERROR,
    ModalAppsError,
    ModalAppsService,
    scope_for,
)

from .support import FakeClient, PROFILES, app_row, save_snapshot, store

pytestmark = pytest.mark.slow_sandbox


def service_with(snapshots, **kwargs):
    defaults = {
        "profiles": lambda: PROFILES,
        "client_for_profile": lambda profile: FakeClient(profile),
    }
    defaults.update(kwargs)
    return ModalAppsService(snapshots, **defaults)


def test_stop_success_removes_only_requested_apps_preserving_timestamps(tmp_path):
    snapshots = store(tmp_path)
    save_snapshot(
        snapshots, "alpha", "main",
        [app_row("ap-1", "billing"), app_row("ap-2", "keep"), app_row("ap-3", "cleanup")],
        "2026-12-27T09:00:00+00:00",
    )
    stopped: list[tuple[str, str]] = []

    def stop_app(app_id, client):
        stopped.append((app_id, client.name))

    service = service_with(snapshots, stop_app=stop_app)
    with patch("modal.Environment.from_name", side_effect=AssertionError("stop must not list Apps")), \
            patch("modal.Sandbox.list", side_effect=AssertionError("stop must not list Sandboxes")):
        result = service.stop("alpha", ["ap-1", "ap-3"])

    assert stopped == [("ap-1", "alpha"), ("ap-3", "alpha")]
    assert result["profile"] == "alpha"
    assert result["results"] == [
        {"app_id": "ap-1", "ok": True, "error": None},
        {"app_id": "ap-3", "ok": True, "error": None},
    ]
    alpha = next(group for group in result["groups"] if group["profile"] == "alpha")
    assert [app["app_id"] for app in alpha["apps"]] == ["ap-2"]
    assert (alpha["refreshed_at"], alpha["attempted_at"], alpha["error"]) == (
        "2026-12-27T09:00:00+00:00", "2026-12-27T09:00:00+00:00", None,
    )
    stored = snapshots.read(DATASET, scope_for("alpha", "main"))
    assert [app["app_id"] for app in stored["payload"]["apps"]] == ["ap-2"]
    assert (stored["refreshed_at"], stored["attempted_at"], stored["error"]) == (
        "2026-12-27T09:00:00+00:00", "2026-12-27T09:00:00+00:00", None,
    )


def test_stop_preserves_previous_refresh_error_attempt_time_and_snapshot_timestamp(tmp_path):
    snapshots = store(tmp_path)
    save_snapshot(snapshots, "alpha", "main", [app_row("ap-1"), app_row("ap-2")], "2026-12-27T09:00:00+00:00")
    snapshots.save_failure(DATASET, scope_for("alpha", "main"), "Modal Apps could not be refreshed. Try again.", "2026-12-27T09:10:00+00:00")

    result = service_with(snapshots, stop_app=lambda app_id, client: None).stop("alpha", ["ap-1"])

    alpha = next(group for group in result["groups"] if group["profile"] == "alpha")
    assert [app["app_id"] for app in alpha["apps"]] == ["ap-2"]
    assert alpha["refreshed_at"] == "2026-12-27T09:00:00+00:00"
    assert alpha["attempted_at"] == "2026-12-27T09:10:00+00:00"
    assert alpha["error"] == "Modal Apps could not be refreshed. Try again."
    stored = snapshots.read(DATASET, scope_for("alpha", "main"))
    assert stored["attempted_at"] == "2026-12-27T09:10:00+00:00"
    assert stored["error"] == "Modal Apps could not be refreshed. Try again."


def test_partial_failure_keeps_failed_row_with_fixed_error_and_success_removes_other(tmp_path):
    snapshots = store(tmp_path)
    save_snapshot(snapshots, "alpha", "main", [app_row("ap-ok"), app_row("ap-bad")])

    def stop_app(app_id, client):
        if app_id == "ap-bad":
            raise RuntimeError("Modal rejected token as-secret raw response")

    result = service_with(snapshots, stop_app=stop_app).stop("alpha", ["ap-ok", "ap-bad"])

    assert result["results"] == [
        {"app_id": "ap-ok", "ok": True, "error": None},
        {"app_id": "ap-bad", "ok": False, "error": STOP_ERROR},
    ]
    assert "as-secret" not in str(result)
    alpha = next(group for group in result["groups"] if group["profile"] == "alpha")
    assert [app["app_id"] for app in alpha["apps"]] == ["ap-bad"]
    assert alpha["apps"][0]["error"] == STOP_ERROR
    stored = snapshots.read(DATASET, scope_for("alpha", "main"))
    assert stored["payload"]["apps"][0]["error"] == STOP_ERROR
    assert "as-secret" not in str(stored)


def test_stop_deduplicates_app_ids_preserving_order(tmp_path):
    snapshots = store(tmp_path)
    save_snapshot(snapshots, "alpha", "main", [app_row("ap-1"), app_row("ap-2")])
    stopped: list[str] = []
    result = service_with(snapshots, stop_app=lambda app_id, client: stopped.append(app_id)).stop(
        "alpha", ["ap-2", "ap-1", "ap-2", " ap-1 "]
    )

    assert stopped == ["ap-2", "ap-1"]
    assert [item["app_id"] for item in result["results"]] == ["ap-2", "ap-1"]


def test_unknown_profile_is_404_and_never_calls_modal(tmp_path):
    calls = []
    service = service_with(
        store(tmp_path),
        client_for_profile=lambda profile: calls.append(profile),
        stop_app=lambda app_id, client: calls.append(app_id),
    )

    with pytest.raises(ModalAppsError) as caught:
        service.stop("ghost", ["ap-1"])

    assert caught.value.status == 404
    assert str(caught.value) == UNKNOWN_PROFILE_ERROR
    assert calls == []


@pytest.mark.parametrize(("profile", "app_ids"), [
    (None, ["ap-1"]),
    ("", ["ap-1"]),
    ("   ", ["ap-1"]),
    (7, ["ap-1"]),
    ("alpha", None),
    ("alpha", []),
    ("alpha", "ap-1"),
    ("alpha", ["ap-1", ""]),
    ("alpha", ["ap-1", 3]),
    ("alpha", ["ap-1", "   "]),
    ("x" * 201, ["ap-1"]),
    ("alpha", ["x" * 201]),
])
def test_malformed_stop_body_is_422_without_calling_modal(tmp_path, profile, app_ids):
    calls = []
    service = service_with(
        store(tmp_path),
        client_for_profile=lambda name: calls.append(name),
        stop_app=lambda app_id, client: calls.append(app_id),
    )

    with pytest.raises(ModalAppsError) as caught:
        service.stop(profile, app_ids)

    assert caught.value.status == 422
    assert str(caught.value)
    assert calls == []
    if isinstance(profile, str) and profile:
        assert profile not in str(caught.value)
    if isinstance(app_ids, list):
        assert all(str(item) not in str(caught.value) for item in app_ids if item)


def test_no_saved_snapshot_creates_no_row_and_still_reports_results(tmp_path):
    snapshots = store(tmp_path)
    result = service_with(snapshots, stop_app=lambda app_id, client: None).stop("alpha", ["ap-1"])

    assert result["results"] == [{"app_id": "ap-1", "ok": True, "error": None}]
    assert snapshots.read(DATASET, scope_for("alpha", "main")) is None
    alpha = next(group for group in result["groups"] if group["profile"] == "alpha")
    assert alpha["available"] is False and alpha["apps"] == []


def test_failed_first_refresh_row_without_payload_is_not_given_a_payload_by_stop(tmp_path):
    snapshots = store(tmp_path)
    snapshots.save_failure(DATASET, scope_for("alpha", "main"), "Modal Apps could not be refreshed. Try again.", "2026-12-27T09:00:00+00:00")

    service_with(snapshots, stop_app=lambda app_id, client: None).stop("alpha", ["ap-1"])

    stored = snapshots.read(DATASET, scope_for("alpha", "main"))
    assert stored["payload"] is None
    assert stored["error"] == "Modal Apps could not be refreshed. Try again."


def test_unusable_client_is_fixed_503_without_raw_text_or_stop_call(tmp_path):
    calls = []
    service = service_with(
        store(tmp_path),
        client_for_profile=lambda profile: (_ for _ in ()).throw(RuntimeError("token as-secret")),
        stop_app=lambda app_id, client: calls.append(app_id),
    )

    with pytest.raises(ModalAppsError) as caught:
        service.stop("alpha", ["ap-1"])

    assert caught.value.status == 503
    assert str(caught.value) == CLIENT_ERROR
    assert "as-secret" not in str(caught.value)
    assert calls == []


def test_unreadable_config_is_fixed_503_without_modal_calls(tmp_path):
    def broken():
        raise RuntimeError("secret as-token")

    service = service_with(store(tmp_path), profiles=broken)

    with pytest.raises(ModalAppsError) as caught:
        service.stop("alpha", ["ap-1"])

    assert caught.value.status == 503
    assert str(caught.value) == CONFIG_ERROR
    assert "as-token" not in str(caught.value)


def test_stop_runs_at_most_six_apps_concurrently_and_preserves_request_order(tmp_path):
    snapshots = store(tmp_path)
    app_ids = [f"ap-{index}" for index in range(10)]
    active = 0
    max_active = 0
    lock = threading.Lock()
    six_running = threading.Event()
    release = threading.Event()

    def stop_app(app_id, client):
        nonlocal active, max_active
        with lock:
            active += 1
            max_active = max(max_active, active)
            if active >= 6:
                six_running.set()
        release.wait(5)
        with lock:
            active -= 1

    service = service_with(snapshots, stop_app=stop_app)
    box: dict[str, object] = {}

    def run():
        box["result"] = service.stop("alpha", app_ids)

    worker = threading.Thread(target=run)
    worker.start()
    try:
        assert six_running.wait(3), "expected six concurrent stops"
        assert max_active == 6
    finally:
        release.set()
        worker.join(5)

    result = box["result"]
    assert [item["app_id"] for item in result["results"]] == app_ids
    assert all(item["ok"] for item in result["results"])


def test_default_stop_seam_uses_public_app_stop_with_profile_client(tmp_path):
    snapshots = store(tmp_path)
    save_snapshot(snapshots, "alpha", "main", [app_row("ap-1")])
    app_handle = MagicMock()
    service = ModalAppsService(
        snapshots,
        profiles=lambda: PROFILES,
        client_for_profile=lambda profile: FakeClient(profile),
    )
    with patch("modal.App._new_remote", return_value=app_handle) as new_remote:
        result = service.stop("alpha", ["ap-1"])

    assert result["results"] == [{"app_id": "ap-1", "ok": True, "error": None}]
    assert new_remote.call_count == 1
    args = new_remote.call_args.args
    assert (args[0], args[1]) == ("", "ap-1")
    assert isinstance(args[3], FakeClient) and args[3].name == "alpha"
    app_handle.stop.assert_called_once_with(client=args[3])
