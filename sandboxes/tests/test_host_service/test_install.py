"""Host-service install, update, rollback, verification, and refusal tests (ADR 0248)."""

from __future__ import annotations

import json

import pytest

from sandbox.host_service._installer import HostServiceManager
from sandbox.host_service._paths import HostServiceLayout
from sandbox.host_service._transport import HostServiceError
from sandbox.release_channel import ReleaseDowngradeError, ReleaseIntegrityError

from ._fake_host import (
    COMMIT_1,
    COMMIT_2,
    VERSION_1,
    VERSION_2,
    FakeHost,
    ReleaseFixture,
    base_env,
    make_channel,
)

pytestmark = pytest.mark.slow_sandbox

LAYOUT = HostServiceLayout()
LIVE_DATA = LAYOUT.data_dir("live")
DATA_SENTINEL = f"{LIVE_DATA}/factory.db"


class Harness:
    def __init__(self, tmp_path, fixture=None, *, omit_lock: bool = False):
        self.tmp_path = tmp_path
        self.fixture = fixture or ReleaseFixture(omit_lock=omit_lock)
        self.state = {"manifest": self.fixture.payload, "archive": self.fixture.archive}
        self.host = FakeHost(layout=LAYOUT)
        self.host.files[DATA_SENTINEL] = "existing-data"
        self.channel = make_channel(tmp_path, self.state)
        self.logs: list[str] = []
        self.manager = self._manager()

    def _manager(self):
        return HostServiceManager(
            transport=self.host,
            factory_root=self.tmp_path,
            env_map=base_env(),
            role="live",
            channel=self.channel,
            layout=LAYOUT,
            verify_attempts=1,
            sleep=lambda _seconds: None,
            log_cb=self.logs.append,
        )

    def use_release(self, version=VERSION_2, commit=COMMIT_2, *, omit_lock=False):
        fixture = ReleaseFixture(version, commit, omit_lock=omit_lock)
        self.fixture = fixture
        self.state["manifest"] = fixture.payload
        self.state["archive"] = fixture.archive
        return fixture

    def data_untouched(self):
        assert self.host.files[DATA_SENTINEL] == "existing-data"
        for call in self.host.calls:
            for item in call:
                if isinstance(item, str) and item.startswith(LIVE_DATA) and item != DATA_SENTINEL:
                    raise AssertionError(f"host-service touched data path in call {call!r}")
            if call[0] in {"write", "upload", "remove", "activate"}:
                assert LIVE_DATA not in call, f"host-service mutated a data path: {call!r}"

    def active(self):
        state = self.host.files.get(LAYOUT.state_path("live"))
        return json.loads(state) if state else None


def test_fresh_install_renders_env_unit_activates_and_verifies(tmp_path):
    h = Harness(tmp_path)
    result = h.manager.install()

    active = result["active"]
    assert result["action"] == "install" and result["role"] == "live"
    assert active["version"] == VERSION_1 and active["commit"] == COMMIT_1
    assert result["previous"] is None
    assert result["bind_address"] == "172.24.0.1" and result["port"] == 8780
    release_dir = active["release_dir"]
    assert release_dir == f"/opt/factory-backend/live/releases/{VERSION_1}-{COMMIT_1[:12]}"
    env_text = h.host.files[f"{release_dir}/.env"]
    assert h.host.modes[f"{release_dir}/.env"] == "0600"
    for key in (
        "FACTORY_INSTANCE_ROLE=live", "FACTORY_BACKEND_LOCAL=1", "FACTORY_MAINTENANCE_TRACKING=1",
        "FACTORY_BACKEND_HOST=172.24.0.1", "FACTORY_BACKEND_PORT=8780",
        f"FACTORY_DATA_DIR={LIVE_DATA}", f"FACTORY_STATE_DB_PATH={DATA_SENTINEL}",
        "T3_HOST_BASE_DIR=/opt/t3-host/state", "T3_HOST_PUBLIC_URL=https://t3.apps.example.com",
        "FACTORY_PUBLIC_URL=https://apps.example.com", f"SOFTWARE_FACTORY_COMMIT={COMMIT_1}",
        "FACTORY_HOST_SERVICE=1", f"FACTORY_HOST_SERVICE_TOOLS_DIR={release_dir}/tools",
        "OPENCODE_DISABLE_AUTOUPDATE=1", "AGY_CLI_DISABLE_AUTO_UPDATE=1",
    ):
        assert key in env_text, key
    assert "CONTAINER_NAME" not in env_text and "COMPOSE_PROFILES" not in env_text

    unit = h.host.files[f"{release_dir}/factory-backend.service"]
    assert h.host.modes[f"{release_dir}/factory-backend.service"] == "0644"
    assert "--host 172.24.0.1 --port 8780 --workers 1" in unit
    assert (
        f'Environment="PATH=/opt/factory-backend/live/current/tools/bin:'
        f'/opt/factory-backend/live/current/tools/node/bin:'
        '/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"'
    ) in unit
    active_unit = h.host.files[LAYOUT.unit_path("live")]
    assert active_unit == unit and h.host.modes[LAYOUT.unit_path("live")] == "0644"
    assert h.host.current[LAYOUT.role_dir("live")] == active["release_id"]
    assert sorted(h.host.uploads[release_dir]) == [
        "README.md", "pyproject.toml", "requirements-host.lock", "sandboxes", "sandboxes/__init__.py",
    ]
    assert h.host.verify_calls == [("172.24.0.1:8780", f"{release_dir}/.env", active["release_id"])]
    assert ("daemon_reload",) in h.host.calls
    assert ("enable", "factory-backend-live.service") in h.host.calls
    assert ("restart", "factory-backend-live.service") in h.host.calls
    state = h.active()
    assert state["active"]["version"] == VERSION_1 and state["previous"] is None
    assert h.host.modes[LAYOUT.state_path("live")] == "0600"
    assert h.channel.applied_version() == VERSION_1
    assert h.channel.applied_release()["commit"] == COMMIT_1
    assert h.host.files[DATA_SENTINEL] == "existing-data"
    h.data_untouched()


def test_update_retains_previous_release_and_keeps_data(tmp_path):
    h = Harness(tmp_path)
    h.manager.install()
    first = h.active()["active"]
    h.use_release()
    result = h.manager.update()

    assert result["action"] == "update" and result["unchanged"] is False
    state = h.active()
    assert state["active"]["version"] == VERSION_2
    assert state["previous"]["release_id"] == first["release_id"]
    assert state["previous"]["version"] == VERSION_1
    assert first["release_dir"] in h.host.dirs
    assert f"SOFTWARE_FACTORY_COMMIT={COMMIT_1}" in h.host.files[f"{first['release_dir']}/.env"]
    assert f"SOFTWARE_FACTORY_COMMIT={COMMIT_2}" in h.host.files[state["active"]["env_file"]]
    assert f"FACTORY_HOST_SERVICE_TOOLS_DIR={first['release_dir']}/tools" in h.host.files[
        first["env_file"]
    ]
    assert f"FACTORY_HOST_SERVICE_TOOLS_DIR={state['active']['release_dir']}/tools" in h.host.files[
        state["active"]["env_file"]
    ]
    assert h.host.current[LAYOUT.role_dir("live")] == state["active"]["release_id"]
    assert h.host.verify_calls[-1][2] == state["active"]["release_id"]
    assert h.channel.applied_version() == VERSION_2
    assert h.host.files[DATA_SENTINEL] == "existing-data"
    h.data_untouched()


def test_update_verification_failure_restores_previous_release_unit_and_state(tmp_path):
    h = Harness(tmp_path)
    h.manager.install()
    first = h.active()["active"]
    h.manager._env_map["FACTORY_HOST_SERVICE_LIVE_PORT"] = "8790"
    h.use_release()
    h.host.fail_verify_commits = {COMMIT_2}

    with pytest.raises(HostServiceError, match="failed verification") as caught:
        h.manager.update()

    assert "previous release restored" in str(caught.value)
    state = h.active()
    assert state["active"]["release_id"] == first["release_id"]
    assert state["active"]["version"] == VERSION_1 and state["previous"] is None
    assert h.host.current[LAYOUT.role_dir("live")] == first["release_id"]
    restored_unit = h.host.files[LAYOUT.unit_path("live")]
    assert "--port 8780 --workers 1" in restored_unit
    assert h.host.verify_calls[-1][2] == first["release_id"]
    second_dir = f"/opt/factory-backend/live/releases/{VERSION_2}-{COMMIT_2[:12]}"
    assert second_dir not in h.host.dirs
    assert second_dir not in h.host.uploads
    assert h.channel.applied_version() == VERSION_1
    assert h.host.files[DATA_SENTINEL] == "existing-data"
    h.data_untouched()


def test_update_prepare_failure_leaves_active_release_and_removes_failed_dir(tmp_path):
    h = Harness(tmp_path)
    h.manager.install()
    first = h.active()["active"]
    h.use_release()
    h.host.fail_environment = True
    calls_before = len(h.host.calls)
    with pytest.raises(HostServiceError, match="pip install failed"):
        h.manager.update()

    state = h.active()
    assert state["active"]["release_id"] == first["release_id"]
    assert h.host.current[LAYOUT.role_dir("live")] == first["release_id"]
    second_dir = f"/opt/factory-backend/live/releases/{VERSION_2}-{COMMIT_2[:12]}"
    assert second_dir not in h.host.dirs
    new_calls = h.host.calls[calls_before:]
    assert not any(call[0] in {"restart", "enable", "activate"} for call in new_calls)
    assert h.channel.applied_version() == VERSION_1
    assert h.host.files[DATA_SENTINEL] == "existing-data"
    h.data_untouched()


def test_fresh_install_verification_failure_cleans_up_without_touching_data(tmp_path):
    h = Harness(tmp_path)
    h.host.fail_verify_commits = {COMMIT_1}
    with pytest.raises(HostServiceError, match="failed verification") as caught:
        h.manager.install()

    assert "removing the failed fresh install" in " ".join(h.logs)
    release_dir = f"/opt/factory-backend/live/releases/{VERSION_1}-{COMMIT_1[:12]}"
    assert release_dir not in h.host.dirs and release_dir not in h.host.uploads
    assert LAYOUT.unit_path("live") not in h.host.files
    assert LAYOUT.state_path("live") not in h.host.files
    assert LAYOUT.role_dir("live") not in h.host.current
    assert ("stop", "factory-backend-live.service") in h.host.calls
    assert h.channel.applied_version() is None
    assert h.host.files[DATA_SENTINEL] == "existing-data"
    h.data_untouched()
    assert "failed verification" in str(caught.value)


def test_rollback_restores_previous_release_and_records_applied_version(tmp_path):
    h = Harness(tmp_path)
    h.manager.install()
    first = h.active()["active"]
    h.use_release()
    h.manager.update()
    second = h.active()["active"]
    assert h.channel.applied_version() == VERSION_2

    result = h.manager.rollback()

    assert result["action"] == "rollback"
    state = h.active()
    assert state["active"]["release_id"] == first["release_id"]
    assert state["previous"]["release_id"] == second["release_id"]
    assert h.host.current[LAYOUT.role_dir("live")] == first["release_id"]
    assert h.host.verify_calls[-1][2] == first["release_id"]
    assert f"FACTORY_HOST_SERVICE_TOOLS_DIR={first['release_dir']}/tools" in h.host.files[
        first["env_file"]
    ]
    assert f"FACTORY_HOST_SERVICE_TOOLS_DIR={second['release_dir']}/tools" in h.host.files[
        second["env_file"]
    ]
    assert h.channel.applied_version() == VERSION_1
    assert h.channel.applied_release()["commit"] == COMMIT_1
    assert second["release_dir"] in h.host.dirs
    assert h.host.files[DATA_SENTINEL] == "existing-data"
    h.data_untouched()


def test_failed_rollback_restores_the_active_release_and_keeps_state(tmp_path):
    h = Harness(tmp_path)
    h.manager.install()
    first = h.active()["active"]
    h.use_release()
    h.manager.update()
    second = h.active()["active"]
    h.host.fail_verify_commits = {COMMIT_1}
    with pytest.raises(HostServiceError, match="Host-service rollback failed") as caught:
        h.manager.rollback()

    assert "the active release was restored" in str(caught.value)
    state = h.active()
    assert state["active"]["release_id"] == second["release_id"]
    assert state["previous"]["release_id"] == first["release_id"]
    assert h.host.current[LAYOUT.role_dir("live")] == second["release_id"]
    restored_unit = h.host.files[LAYOUT.unit_path("live")]
    assert "--port 8780 --workers 1" in restored_unit
    assert h.channel.applied_version() == VERSION_2
    assert h.host.files[DATA_SENTINEL] == "existing-data"
    h.data_untouched()


def test_explicit_downgrade_is_refused_before_any_host_mutation(tmp_path):
    h = Harness(tmp_path)
    h.channel.record_applied_fields(
        version=VERSION_2, commit=COMMIT_2, release_tag=VERSION_2,
        manifest_url="https://example.com/release.json", fingerprint="f" * 64,
    )
    with pytest.raises(ReleaseDowngradeError):
        h.manager.install()
    assert [call[0] for call in h.host.calls] == ["read"]
    assert h.host.files[DATA_SENTINEL] == "existing-data"


def test_checksum_failure_is_refused_before_any_host_mutation(tmp_path):
    fixture = ReleaseFixture()
    fixture.set_manifest_sha("f" * 64)
    h = Harness(tmp_path, fixture)
    with pytest.raises(ReleaseIntegrityError, match="checksum"):
        h.manager.install()
    assert [call[0] for call in h.host.calls] == ["read"]
    assert h.host.uploads == {}


def test_archive_without_committed_lock_is_refused_before_upload(tmp_path):
    h = Harness(tmp_path, ReleaseFixture(omit_lock=True))
    with pytest.raises(HostServiceError, match="requirements-host.lock"):
        h.manager.install()
    assert [call[0] for call in h.host.calls] == ["read"]
    assert h.host.uploads == {}


def test_install_already_installed_update_uninstalled_and_rollback_without_previous_refuse(tmp_path):
    h = Harness(tmp_path)
    with pytest.raises(HostServiceError, match="not installed"):
        h.manager.update()
    with pytest.raises(HostServiceError, match="no previous release"):
        h.manager.rollback()
    h.manager.install()
    with pytest.raises(HostServiceError, match="already installed"):
        h.manager.install()
    h.use_release()
    h.manager.update()
    h.manager.rollback()
    h.host.fail_verify_commits = {COMMIT_2}
    # After rollback the retained "previous" is v2; rollback into a failing verify restores v1.
    original_commit = h.active()["active"]["commit"]
    with pytest.raises(HostServiceError):
        h.manager.rollback()
    assert h.active()["active"]["commit"] == original_commit


def test_status_reports_installed_state_and_defaults(tmp_path):
    h = Harness(tmp_path)
    before = h.manager.status()
    assert before["installed"] is False and before["active"] is None
    assert before["role"] == "live" and before["bind_address"] == "172.24.0.1" and before["port"] == 8780
    h.manager.install()
    after = h.manager.status()
    assert after["installed"] is True
    assert after["active"]["version"] == VERSION_1
    assert after["service_name"] == "factory-backend-live.service"
    assert after["unit_path"] == "/etc/systemd/system/factory-backend-live.service"
    assert "WEB_UI_PASSWORD" not in json.dumps(after)
    assert "dashboard-secret" not in json.dumps(after)


def test_install_is_idempotent_when_active_release_matches_requested_latest(tmp_path):
    h = Harness(tmp_path)
    h.manager.install()
    mutating_before = [call for call in h.host.calls if call[0] != "read"]
    result = h.manager.update()
    assert result["action"] == "update" and result["unchanged"] is True
    assert result["active"]["version"] == VERSION_1
    assert [call for call in h.host.calls if call[0] != "read"] == mutating_before


def test_existing_release_directory_is_not_removed_when_upload_refuses_it(tmp_path):
    h = Harness(tmp_path)
    release_dir = f"/opt/factory-backend/live/releases/{VERSION_1}-{COMMIT_1[:12]}"
    h.host.dirs.add(release_dir)
    h.host.files[f"{release_dir}/keep.txt"] = "pre-existing release data"
    with pytest.raises(HostServiceError, match="destination exists"):
        h.manager.install()

    assert release_dir in h.host.dirs
    assert h.host.files[f"{release_dir}/keep.txt"] == "pre-existing release data"
    assert not any(call[0] == "remove" and call[1] == release_dir for call in h.host.calls)
    assert h.active() is None
    assert h.host.files[DATA_SENTINEL] == "existing-data"
    h.data_untouched()


def test_fresh_install_cleanup_failure_keeps_release_tree_for_operator(tmp_path):
    h = Harness(tmp_path)
    h.host.fail_verify_commits = {COMMIT_1}
    h.host.fail_stop_service = True
    with pytest.raises(HostServiceError, match="cleanup after failed install failed") as caught:
        h.manager.install()

    release_dir = f"/opt/factory-backend/live/releases/{VERSION_1}-{COMMIT_1[:12]}"
    assert release_dir in h.host.dirs
    assert h.host.current[LAYOUT.role_dir("live")] == f"{VERSION_1}-{COMMIT_1[:12]}"
    assert "failed release directory removed" not in str(caught.value)
    assert "systemctl stop failed" in str(caught.value)
    assert h.host.files[DATA_SENTINEL] == "existing-data"
    h.data_untouched()


def test_archive_without_pyproject_refuses_lock_agreement_before_upload(tmp_path):
    h = Harness(tmp_path, ReleaseFixture(omit_pyproject=True))
    with pytest.raises(HostServiceError, match="pyproject.toml"):
        h.manager.install()
    assert [call[0] for call in h.host.calls] == ["read"]
    assert h.host.uploads == {}


def test_archive_with_lock_pin_outside_pyproject_constraint_is_refused(tmp_path):
    bad_pyproject = b'[project]\nname = "software-factory"\ndependencies = ["modal>=99.0"]\n'
    fixture = ReleaseFixture(extra_files={"pyproject.toml": bad_pyproject})
    h = Harness(tmp_path, fixture)
    with pytest.raises(HostServiceError, match="does not satisfy pyproject requirement") as caught:
        h.manager.install()
    assert "modal" in str(caught.value)
    assert [call[0] for call in h.host.calls] == ["read"]
    assert h.host.uploads == {}
