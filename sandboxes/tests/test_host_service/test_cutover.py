"""Offline dry checks for Preview/Production host-service cutover and undo orchestration (ADR 0248, S5)."""

from __future__ import annotations

import json

import pytest

from sandbox.caddy_wildcard import render_wildcard_site
from sandbox.host_api import render_host_api_route
from sandbox.host_service._installer import HostServiceManager
from sandbox.host_service._paths import HostServiceLayout
from sandbox.host_service._routes import container_for_role, stack_env_path
from sandbox.host_service._transport import HostServiceError
from sandbox.preview_release import staging_route_snippet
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
READ_CALLS = {
    "read", "directory_exists", "container_exists", "container_running", "service_active",
    "verify_backend", "verify_origin",
}
MUTATING_CALLS = {
    "write", "upload", "remove", "install_environment", "activate", "enable", "restart", "stop",
    "daemon_reload", "route_apply", "container_stop", "container_start",
}


def _mutations(calls):
    return [call for call in calls if call[0] not in READ_CALLS]


class Harness:
    def __init__(self, tmp_path, *, role="live", env_extra=None, fixture=None):
        self.role = role
        self.dir = tmp_path / role
        self.dir.mkdir(parents=True, exist_ok=True)
        self.fixture = fixture or ReleaseFixture()
        self.state = {"manifest": self.fixture.payload, "archive": self.fixture.archive}
        self.host = FakeHost(layout=LAYOUT)
        self.old_container = container_for_role(role)
        self.host.containers = {
            "caddy": {"running": True},
            self.old_container: {"running": True},
        }
        self.data_dir = LAYOUT.data_dir(role)
        self.data_sentinel = f"{self.data_dir}/factory.db"
        self.host.files[self.data_sentinel] = "existing-data"
        self.host.directories.add(self.data_dir)
        self.host.files[stack_env_path(role)] = (
            f"SOFTWARE_FACTORY_COMMIT={self.host.old_commits[self.old_container]}\n"
        )
        self.env_map = {**base_env(), **(env_extra or {})}
        secrets = self.env_map.get("SECRETS_STORE_UPSTREAM")
        if role == "staging":
            self.route_path = "/opt/caddy/conf/apps/factory-staging.caddy"
            self.host.files[self.route_path] = staging_route_snippet(
                "staging.apps.example.com", "factory-staging-backend:8000", "apps.example.com", web_upstream=None,
            )
        else:
            self.wildcard_path = "/opt/caddy/conf/sites/apps-wildcard.caddy"
            self.host_api_path = "/opt/caddy/conf/apps/factory-host-api.caddy"
            self.host.files[self.wildcard_path] = render_wildcard_site(
                "apps.example.com", dashboard_upstream="factory-backend:8000",
            )
            self.host.files[self.host_api_path] = render_host_api_route(
                "https://api.apps.example.com",
                factory_upstream="factory-backend:8000",
                secrets_store_upstream=secrets,
                base_domain="apps.example.com",
            )
        self.channel = make_channel(self.dir, self.state)
        self.logs: list[str] = []
        self.manager = HostServiceManager(
            transport=self.host,
            factory_root=self.dir,
            env_map=self.env_map,
            role=role,
            channel=self.channel,
            layout=LAYOUT,
            verify_attempts=1,
            sleep=lambda _seconds: None,
            log_cb=self.logs.append,
        )

    def use_release(self, version=VERSION_2, commit=COMMIT_2):
        fixture = ReleaseFixture(version, commit)
        self.fixture = fixture
        self.state["manifest"] = fixture.payload
        self.state["archive"] = fixture.archive
        return fixture

    def cutover_state(self):
        raw = self.host.files.get(LAYOUT.cutover_state_path(self.role))
        return json.loads(raw) if raw else None

    def data_untouched(self):
        assert self.host.files[self.data_sentinel] == "existing-data"
        for call in self.host.calls:
            if call[0] not in MUTATING_CALLS:
                continue
            for item in call:
                if isinstance(item, str) and (
                    item == self.data_dir or item.startswith(self.data_dir + "/")
                ):
                    raise AssertionError(f"host-service mutated a data path in call {call!r}")

    def assert_no_mutations(self):
        assert _mutations(self.host.calls) == []
        self.data_untouched()


def _index(calls, predicate):
    return next(index for index, call in enumerate(calls) if predicate(call))


def test_preview_cutover_stops_container_first_switches_routes_and_verifies(tmp_path):
    h = Harness(tmp_path, role="staging")
    result = h.manager.cutover(version=VERSION_1, commit=COMMIT_1)

    assert result["action"] == "cutover" and result["role"] == "staging"
    assert result["phase"] == "complete" and result["unchanged"] is False
    assert result["target"]["version"] == VERSION_1 and result["target"]["commit"] == COMMIT_1
    assert result["old_container"] == "factory-staging-backend"
    assert result["old_upstream"] == "factory-staging-backend:8000"
    assert result["new_upstream"] == "172.24.0.1:8781"
    assert result["routes"] == ["conf/apps/factory-staging.caddy"]
    assert set(result["origins"]) == {
        "https://staging.apps.example.com", "https://preview-api.apps.example.com",
    }
    assert not h.host.container_running("factory-staging-backend")
    assert "factory-backend-staging.service" in h.host.active_services
    active = json.loads(h.host.files[LAYOUT.state_path("staging")])["active"]
    assert active["version"] == VERSION_1 and active["commit"] == COMMIT_1
    route = h.host.files[h.route_path]
    assert "reverse_proxy 172.24.0.1:8781" in route
    assert "factory-staging-backend:8000" not in route
    assert "host preview-api.apps.example.com" in route
    assert "redir https://sf-factory-preview.vercel.app{uri} 302" in route
    saved = h.cutover_state()
    assert saved["phase"] == "complete"
    assert "factory-staging-backend:8000" in saved["routes"][0]["previous"]
    assert h.host.modes[LAYOUT.cutover_state_path("staging")] == "0600"
    assert h.host.origin_calls == [
        ("https://staging.apps.example.com", active["env_file"]),
        ("https://preview-api.apps.example.com", active["env_file"]),
    ]

    calls = h.host.calls
    stop_index = _index(calls, lambda call: call[0] == "container_stop")
    activation_index = _index(
        calls, lambda call: call[0] == "restart" and call[1] == "factory-backend-staging.service",
    )
    bind_index = _index(calls, lambda call: call[0] == "verify_backend")
    route_index = _index(calls, lambda call: call[0] == "route_apply")
    origin_index = _index(calls, lambda call: call[0] == "verify_origin")
    assert stop_index < activation_index < bind_index < route_index < origin_index
    assert ("write", LAYOUT.cutover_state_path("staging"), "0600") in calls[:stop_index]
    h.data_untouched()


def test_live_cutover_switches_wildcard_and_host_api_routes_preserving_secrets_store(tmp_path):
    h = Harness(tmp_path, role="live", env_extra={"SECRETS_STORE_UPSTREAM": "secrets-store:4000"})
    previous_wildcard = h.host.files[h.wildcard_path]
    previous_host_api = h.host.files[h.host_api_path]
    assert "factory-backend:8000" in previous_wildcard
    assert "secrets-store:4000" in previous_host_api

    result = h.manager.cutover(version=VERSION_1, commit=COMMIT_1)

    assert result["old_container"] == "factory-backend"
    assert result["new_upstream"] == "172.24.0.1:8780"
    assert set(result["routes"]) == {
        "conf/sites/apps-wildcard.caddy", "conf/apps/factory-host-api.caddy",
    }
    assert set(result["origins"]) == {"https://apps.example.com", "https://api.apps.example.com"}
    wildcard = h.host.files[h.wildcard_path]
    host_api = h.host.files[h.host_api_path]
    assert "reverse_proxy 172.24.0.1:8780" in wildcard
    assert "reverse_proxy 172.24.0.1:8780" in host_api
    assert "factory-backend:8000" not in wildcard and "factory-backend:8000" not in host_api
    assert "secrets-store:4000" in host_api and "path /secrets-api/*" in host_api
    assert "host api.apps.example.com" in host_api
    saved = h.cutover_state()
    previous_by_path = {item["relative"]: item["previous"] for item in saved["routes"]}
    assert previous_by_path["conf/sites/apps-wildcard.caddy"] == previous_wildcard
    assert previous_by_path["conf/apps/factory-host-api.caddy"] == previous_host_api
    assert not h.host.container_running("factory-backend")
    assert "factory-backend-live.service" in h.host.active_services
    assert [item[0] for item in h.host.origin_calls] == [
        "https://apps.example.com", "https://api.apps.example.com",
    ]
    h.data_untouched()


@pytest.mark.parametrize(
    ("role", "scenario", "pattern"),
    [
        ("staging", "caddy_stopped", "Caddy container"),
        ("live", "old_stopped", "factory-backend"),
        ("staging", "old_missing", "existing factory-staging-backend"),
        ("live", "data_missing", "data directory"),
        ("staging", "route_missing", "existing route file"),
        ("live", "route_upstream", "does not point at the container upstream"),
        ("staging", "bind_invalid", "FACTORY_HOST_SERVICE_BIND_ADDRESS"),
        ("live", "creds_missing", "Missing"),
        ("live", "secrets_missing", "SECRETS_STORE_UPSTREAM"),
    ],
)
def test_cutover_preconditions_refuse_before_any_host_mutation(tmp_path, role, scenario, pattern):
    h = Harness(tmp_path, role=role)
    if scenario == "caddy_stopped":
        h.host.containers["caddy"]["running"] = False
    elif scenario == "old_stopped":
        h.host.containers[h.old_container]["running"] = False
    elif scenario == "old_missing":
        del h.host.containers[h.old_container]
    elif scenario == "data_missing":
        h.host.directories.discard(h.data_dir)
    elif scenario == "route_missing":
        h.host.files.pop(h.route_path)
    elif scenario == "route_upstream":
        h.host.files[h.wildcard_path] = h.host.files[h.wildcard_path].replace(
            "factory-backend:8000", "other-backend:8000",
        )
    elif scenario == "bind_invalid":
        h.manager._env_map["FACTORY_HOST_SERVICE_BIND_ADDRESS"] = "127.0.0.1"
    elif scenario == "creds_missing":
        h.manager._env_map.pop("WEB_UI_USERNAME", None)
        h.manager._env_map.pop("WEB_UI_PASSWORD", None)
    elif scenario == "secrets_missing":
        h.host.files[h.host_api_path] = render_host_api_route(
            "https://api.apps.example.com",
            factory_upstream="factory-backend:8000",
            secrets_store_upstream="secrets-store:4000",
            base_domain="apps.example.com",
        )

    with pytest.raises(HostServiceError, match=pattern):
        h.manager.cutover(version=VERSION_1, commit=COMMIT_1)
    h.assert_no_mutations()
    assert h.cutover_state() is None


def test_cutover_refuses_missing_lock_checksum_downgrade_and_existing_release_before_mutation(tmp_path):
    h = Harness(tmp_path / "lock", role="staging", fixture=ReleaseFixture(omit_lock=True))
    with pytest.raises(HostServiceError, match="requirements-host.lock"):
        h.manager.cutover(version=VERSION_1, commit=COMMIT_1)
    h.assert_no_mutations()

    bad = ReleaseFixture()
    bad.set_manifest_sha("f" * 64)
    h = Harness(tmp_path / "checksum", role="staging", fixture=bad)
    with pytest.raises(ReleaseIntegrityError, match="checksum"):
        h.manager.cutover(version=VERSION_1, commit=COMMIT_1)
    h.assert_no_mutations()

    h = Harness(tmp_path / "downgrade", role="staging")
    h.channel.record_applied_fields(
        version=VERSION_2, commit=COMMIT_2, release_tag=VERSION_2,
        manifest_url="https://example.com/release.json", fingerprint="f" * 64,
    )
    with pytest.raises(ReleaseDowngradeError):
        h.manager.cutover(version=VERSION_1, commit=COMMIT_1)
    h.assert_no_mutations()

    h = Harness(tmp_path / "exists", role="staging")
    release_dir = f"/opt/factory-backend/staging/releases/{VERSION_1}-{COMMIT_1[:12]}"
    h.host.dirs.add(release_dir)
    with pytest.raises(HostServiceError, match="already exists"):
        h.manager.cutover(version=VERSION_1, commit=COMMIT_1)
    h.assert_no_mutations()


def test_cutover_activation_failure_restores_container_routes_and_reports_both_errors(tmp_path):
    h = Harness(tmp_path, role="staging")
    previous_route = h.host.files[h.route_path]
    h.host.fail_verify_commits = {COMMIT_1}
    with pytest.raises(HostServiceError) as caught:
        h.manager.cutover(version=VERSION_1, commit=COMMIT_1)

    message = str(caught.value)
    assert "failed verification" in message
    assert "restored the previous routes and factory-staging-backend container" in message
    assert h.host.container_running("factory-staging-backend")
    assert "factory-backend-staging.service" not in h.host.active_services
    assert h.host.files[h.route_path] == previous_route
    assert LAYOUT.cutover_state_path("staging") not in h.host.files
    assert LAYOUT.state_path("staging") not in h.host.files
    assert any(call[0] == "verify_origin" for call in h.host.calls)
    h.data_untouched()


def test_cutover_route_switch_failure_restores_previous_routes_and_container(tmp_path):
    h = Harness(tmp_path, role="live")
    previous = {path: h.host.files[path] for path in (h.wildcard_path, h.host_api_path)}
    h.host.fail_route_apply_calls = 1
    with pytest.raises(HostServiceError) as caught:
        h.manager.cutover(version=VERSION_1, commit=COMMIT_1)

    message = str(caught.value)
    assert "simulated route reload failure" in message
    assert "restored the previous routes and factory-backend container" in message
    assert h.host.files[h.wildcard_path] == previous[h.wildcard_path]
    assert h.host.files[h.host_api_path] == previous[h.host_api_path]
    assert "factory-backend" in h.host.containers and h.host.containers["factory-backend"]["running"]
    assert "factory-backend-live.service" not in h.host.active_services
    assert h.cutover_state() is None
    # The host-service release remains installed stopped so a retry can re-activate it.
    assert json.loads(h.host.files[LAYOUT.state_path("live")])["active"]["version"] == VERSION_1
    h.data_untouched()


def test_cutover_routed_verify_failure_restores_container_path(tmp_path):
    h = Harness(tmp_path, role="live")
    previous = {path: h.host.files[path] for path in (h.wildcard_path, h.host_api_path)}
    h.host.fail_origins = {"https://api.apps.example.com": 1}
    with pytest.raises(HostServiceError) as caught:
        h.manager.cutover(version=VERSION_1, commit=COMMIT_1)

    message = str(caught.value)
    assert "simulated routed verification failure" in message
    assert "restored the previous routes and factory-backend container" in message
    assert h.host.files[h.wildcard_path] == previous[h.wildcard_path]
    assert h.host.files[h.host_api_path] == previous[h.host_api_path]
    assert h.host.container_running("factory-backend")
    assert "factory-backend-live.service" not in h.host.active_services
    assert h.cutover_state() is None
    h.data_untouched()


def test_cutover_rollback_failure_keeps_state_and_retry_resumes(tmp_path):
    h = Harness(tmp_path, role="staging")
    h.host.fail_route_apply_calls = 2
    with pytest.raises(HostServiceError) as caught:
        h.manager.cutover(version=VERSION_1, commit=COMMIT_1)

    message = str(caught.value)
    assert "simulated route reload failure" in message
    assert "restoring the previous routes failed" in message
    saved = h.cutover_state()
    assert saved["phase"] == "in-progress"
    assert h.host.container_running("factory-staging-backend")
    assert "factory-backend-staging.service" not in h.host.active_services
    mutations = _mutations(h.host.calls)

    with pytest.raises(HostServiceError, match="interrupted cutover"):
        h.manager.cutover(version=VERSION_2, commit=COMMIT_2)
    assert _mutations(h.host.calls) == mutations

    result = h.manager.cutover(version=VERSION_1, commit=COMMIT_1)
    assert result["phase"] == "complete" and result["unchanged"] is False
    assert h.cutover_state()["phase"] == "complete"
    assert not h.host.container_running("factory-staging-backend")
    assert "factory-backend-staging.service" in h.host.active_services
    assert "reverse_proxy 172.24.0.1:8781" in h.host.files[h.route_path]
    h.data_untouched()


def test_completed_cutover_is_idempotent_and_refuses_target_change_before_mutation(tmp_path):
    h = Harness(tmp_path, role="staging")
    first = h.manager.cutover(version=VERSION_1, commit=COMMIT_1)
    assert first["unchanged"] is False
    mutations = _mutations(h.host.calls)

    second = h.manager.cutover(version=VERSION_1, commit=COMMIT_1)
    assert second["unchanged"] is True and second["phase"] == "complete"
    assert _mutations(h.host.calls) == mutations
    h.data_untouched()

    h.use_release()
    with pytest.raises(HostServiceError, match="already cut over"):
        h.manager.cutover(version=VERSION_2, commit=COMMIT_2)
    assert _mutations(h.host.calls) == mutations
    h.data_untouched()


@pytest.mark.parametrize("role", ["live", "staging"])
def test_undo_restores_previous_container_routes_starts_container_and_is_idempotent(tmp_path, role):
    env_extra = {"SECRETS_STORE_UPSTREAM": "secrets-store:4000"} if role == "live" else None
    h = Harness(tmp_path, role=role, env_extra=env_extra)
    routes = (
        (h.route_path,) if role == "staging" else (h.wildcard_path, h.host_api_path)
    )
    previous = {path: h.host.files[path] for path in routes}
    h.manager.cutover(version=VERSION_1, commit=COMMIT_1)
    active = json.loads(h.host.files[LAYOUT.state_path(role)])["active"]
    h.host.origin_calls.clear()

    result = h.manager.cutover(undo=True)

    assert result["action"] == "cutover-undo" and result["phase"] == "undone"
    assert result["unchanged"] is False
    assert h.host.container_running(h.old_container)
    assert f"factory-backend-{role}.service" not in h.host.active_services
    for path in routes:
        assert h.host.files[path] == previous[path]
    if role == "live":
        assert "reverse_proxy factory-backend:8000" in h.host.files[h.host_api_path]
        assert "secrets-store:4000" in h.host.files[h.host_api_path]
    else:
        assert "reverse_proxy factory-staging-backend:8000" in h.host.files[h.route_path]
    assert h.cutover_state()["phase"] == "undone"
    assert json.loads(h.host.files[LAYOUT.state_path(role)])["active"]["commit"] == active["commit"]
    assert h.host.origin_calls and all(env == stack_env_path(role) for _origin, env in h.host.origin_calls)
    expected_origins = {
        "https://apps.example.com", "https://api.apps.example.com",
    } if role == "live" else {"https://staging.apps.example.com", "https://preview-api.apps.example.com"}
    assert {origin for origin, _env in h.host.origin_calls} == expected_origins
    h.data_untouched()

    mutations = _mutations(h.host.calls)
    second = h.manager.cutover(undo=True)
    assert second["unchanged"] is True and second["phase"] == "undone"
    assert _mutations(h.host.calls) == mutations
    h.data_untouched()

    again = h.manager.cutover(version=VERSION_1, commit=COMMIT_1)
    assert again["phase"] == "complete" and not h.host.container_running(h.old_container)
    h.data_untouched()


def test_undo_without_state_or_with_missing_old_container_refuses_before_mutation(tmp_path):
    h = Harness(tmp_path, role="staging")
    with pytest.raises(HostServiceError, match="nothing to undo"):
        h.manager.cutover(undo=True)
    h.assert_no_mutations()

    h = Harness(tmp_path / "missing", role="live")
    h.manager.cutover(version=VERSION_1, commit=COMMIT_1)
    del h.host.containers["factory-backend"]
    mutations = _mutations(h.host.calls)
    with pytest.raises(HostServiceError, match="does not exist"):
        h.manager.cutover(undo=True)
    assert _mutations(h.host.calls) == mutations
    h.data_untouched()
