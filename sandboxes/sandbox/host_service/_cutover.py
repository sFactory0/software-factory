from collections.abc import Mapping
from typing import Any

from sandbox.app_deploy._config import serialize_dotenv
from sandbox.backend_addresses import host_service_bind
from sandbox.caddy_wildcard import DEFAULT_CADDY_CONTAINER, resolve_apps_base_domain
from sandbox.dashboard_stack_deploy import resolve_deploy_credentials

from ._cutover_state import CUTOVER_SCHEMA_VERSION, CutoverStateStore, cutover_now
from ._env import build_host_service_env
from ._paths import assert_not_data_path
from ._render import render_unit
from ._routes import (
    RoutePlan,
    apply_route_plan,
    build_route_plan,
    container_for_role,
    plan_from_state,
    stack_env_path,
)
from ._transport import HostServiceError


class HostServiceCutover:
    """Coordinates one role's container-to-host-service cutover and its container-path undo."""

    def __init__(self, manager: Any) -> None:
        self.m = manager
        self.transport = manager._transport
        self.layout = manager._layout
        self.role = manager._role
        self.env_map = manager._env_map
        self.states = CutoverStateStore(transport=self.transport, layout=self.layout, role=self.role)
        self._log = manager._log

    # -- public operations --------------------------------------------------------------------------------
    def run(self, *, version: str | None = None, commit: str | None = None, undo: bool = False) -> dict[str, Any]:
        if undo:
            if version or commit:
                raise HostServiceError("cutover --undo cannot be combined with --version or --commit.")
            return self._undo()
        state = self.states.read()
        if state and state.get("phase") == "complete":
            return self._completed(state, version, commit)
        if state and state.get("phase") == "in-progress":
            return self._resume(state, version, commit)
        return self._fresh(version, commit)

    # -- fresh cutover ------------------------------------------------------------------------------------
    def _fresh(self, version: str | None, commit: str | None) -> dict[str, Any]:
        host_state = self.m._read_state()
        base_domain = self._base_domain()
        creds = self._credentials()
        release, entry = self._resolve_release(version, commit, host_state)
        self._render_configuration(entry, base_domain, creds)
        self._require_caddy_running()
        old_container = container_for_role(self.role)
        if not self.transport.container_exists(old_container):
            raise HostServiceError(f"Cutover requires the existing {old_container} container.")
        if not self.transport.container_running(old_container):
            raise HostServiceError(f"Cutover requires the old {old_container} container to be running.")
        self._require_data_dir()
        plan = build_route_plan(
            self.role, base_domain=base_domain, env_map=self.env_map, transport=self.transport,
        )
        state = {
            "schema_version": CUTOVER_SCHEMA_VERSION,
            "role": self.role,
            "phase": "in-progress",
            "base_domain": base_domain,
            "target": {
                "release_id": entry["release_id"],
                "version": entry["version"],
                "commit": entry["commit"],
                "release_tag": entry["release_tag"],
                "manifest_url": entry["manifest_url"],
                "fingerprint": entry["fingerprint"],
                "release_dir": entry["release_dir"],
                "env_file": entry["env_file"],
                "bind_address": entry["bind_address"],
                "port": entry["port"],
            },
            "old_container": plan.old_container,
            "old_upstream": plan.old_upstream,
            "new_upstream": plan.new_upstream,
            "routes": [
                {"relative": item.relative, "previous": item.previous, "cutover": item.cutover}
                for item in plan.files
            ],
            "origins": list(plan.origins),
            "updated_at": cutover_now(),
        }
        self.states.write(state)
        self._log(f"🚀 Cutting over Factory Backend {self.role} to host service {entry['version']}...")
        return self._execute(state, plan)

    def _resume(self, state: dict[str, Any], version: str | None, commit: str | None) -> dict[str, Any]:
        self.states.validate(state)
        target = state["target"]
        if version or commit:
            requested_version = (version or "").strip() or None
            requested_commit = (commit or "").strip().lower() or None
            if (requested_version and requested_version != target["version"]) or (
                requested_commit and requested_commit != target["commit"]
            ):
                raise HostServiceError(
                    f"An interrupted cutover for {target['version']} ({target['commit'][:12]}) is recorded; "
                    "retry the same release or run cutover --undo."
                )
            resolve_version, resolve_commit = version, commit
        else:
            resolve_version, resolve_commit = target["version"], target["commit"]
        host_state = self.m._read_state()
        base_domain = self._base_domain()
        if base_domain != state.get("base_domain"):
            raise HostServiceError(
                "The configured App Base Domain changed since the interrupted cutover; run cutover --undo."
            )
        creds = self._credentials()
        release, entry = self._resolve_release(resolve_version, resolve_commit, host_state)
        if entry["version"] != target["version"] or entry["commit"] != target["commit"]:
            raise HostServiceError(
                f"The release no longer matches the interrupted cutover target {target['version']}."
            )
        if (
            entry["bind_address"] != target.get("bind_address")
            or entry["port"] != target.get("port")
            or host_service_bind(self.role, self.env_map) != state.get("new_upstream")
        ):
            raise HostServiceError(
                "The host-service bind configuration changed since the interrupted cutover; run cutover --undo."
            )
        self._render_configuration(entry, base_domain, creds)
        self._require_caddy_running()
        old_container = state["old_container"]
        if not self.transport.container_exists(old_container):
            raise HostServiceError(f"Cutover cannot resume: old container {old_container} does not exist.")
        self._require_data_dir()
        plan = plan_from_state(state)
        self._log(f"Resuming Factory Backend {self.role} cutover to host service {target['version']}...")
        return self._execute(state, plan)

    def _execute(self, state: dict[str, Any], plan: RoutePlan) -> dict[str, Any]:
        old_container = state["old_container"]
        target = state["target"]
        try:
            self._stop_old_container(old_container)
            active = self._ensure_host_service(target)
            apply_route_plan(self.transport, plan, use_cutover=True)
            self._verify_routed(plan.origins, active["env_file"], expected_commit=target["commit"])
            completed = {**state, "phase": "complete", "updated_at": cutover_now()}
            self.states.write(completed)
            self._log(
                f"✅ Factory Backend {self.role} cut over to host service release {target['version']}."
            )
            return self.states.result(completed, action="cutover", unchanged=False, active=active)
        except Exception as exc:  # noqa: BLE001 - restore container path and report both failures
            self._log(f"❌ Cutover failed; restoring the old {old_container} container path: {exc}")
            errors = self._restore_container_path(state, plan)
            if errors:
                raise HostServiceError(
                    f"Host-service cutover failed: {exc}; restoring the old container path failed: "
                    + "; ".join(errors)
                ) from None
            self.states.remove()
            raise HostServiceError(
                f"Host-service cutover failed: {exc}; restored the previous routes and {old_container} container"
            ) from None

    def _stop_old_container(self, old_container: str) -> None:
        if self.transport.container_running(old_container):
            self._log(f"Stopping old {old_container} container before starting the host service...")
            self.transport.stop_container(old_container)
        if self.transport.container_running(old_container):
            raise HostServiceError(f"Old container {old_container} is still running.")

    def _ensure_host_service(self, target: Mapping[str, Any]) -> dict[str, Any]:
        host_state = self.m._read_state()
        active = (host_state or {}).get("active")
        if active and active.get("version") == target["version"] and active.get("commit") == target["commit"]:
            unit = self.layout.unit_name(self.role)
            if not self.transport.service_active(unit):
                self.transport.enable_service(unit)
                self.transport.restart_service(unit)
            self.m._verify_entry(active)
            return active
        if active:
            self.m.update(version=target["version"], commit=target["commit"])
        else:
            self.m.install(version=target["version"], commit=target["commit"])
        updated = (self.m._read_state() or {}).get("active") or {}
        if updated.get("version") != target["version"] or updated.get("commit") != target["commit"]:
            raise HostServiceError("Host-service activation did not become the cutover target release.")
        return updated

    # -- retry / idempotence ------------------------------------------------------------------------------
    def _completed(self, state: dict[str, Any], version: str | None, commit: str | None) -> dict[str, Any]:
        self.states.validate(state)
        target = state["target"]
        if version or commit:
            release = self.m._resolve_release(version, commit, target["version"])
            resolved = self.m._release_entry(release)
            if resolved["version"] != target["version"] or resolved["commit"] != target["commit"]:
                raise HostServiceError(
                    f"Factory Backend {self.role} is already cut over to host service {target['version']}; "
                    "use host-service update or cutover --undo before changing releases."
                )
        host_state = self.m._read_state()
        active = (host_state or {}).get("active") or {}
        if active.get("version") != target["version"] or active.get("commit") != target["commit"]:
            raise HostServiceError(
                f"Cutover is recorded complete for {target['version']}, but the active host-service release is "
                f"{active.get('version')!r}; refusing conflicting state."
            )
        old_container = state["old_container"]
        if self.transport.container_running(old_container):
            raise HostServiceError(
                f"Cutover is recorded complete for {self.role}, but the old {old_container} container is running; "
                "refusing conflicting state."
            )
        unit = self.layout.unit_name(self.role)
        if not self.transport.service_active(unit):
            raise HostServiceError(
                f"Cutover is recorded complete but {unit} is not active; run host-service install/update or cutover --undo."
            )
        plan = plan_from_state(state)
        for item in plan.files:
            current = self.transport.read_file(item.absolute)
            if current != item.cutover:
                raise HostServiceError(
                    f"Cutover route {item.absolute} no longer matches the host-service cutover route; "
                    "run cutover --undo or re-apply."
                )
        self.m._verify_entry(active)
        self._verify_routed(plan.origins, active["env_file"], expected_commit=target["commit"])
        self._log(f"Factory Backend {self.role} is already cut over to host service {target['version']}.")
        return self.states.result(state, action="cutover", unchanged=True, active=active)

    # -- undo ---------------------------------------------------------------------------------------------
    def _undo(self) -> dict[str, Any]:
        state = self.states.read()
        if state is None:
            raise HostServiceError(
                f"No Factory Backend host-service cutover state exists for {self.role}; nothing to undo."
            )
        self.states.validate(state)
        plan = plan_from_state(state)
        if state.get("phase") == "undone":
            self._verify_undone(state, plan)
            self._log(f"Factory Backend {self.role} is already restored to the container path.")
            active = (self.m._read_state() or {}).get("active")
            return self.states.result(state, action="cutover-undo", unchanged=True, active=active)
        if state.get("phase") not in {"complete", "in-progress"}:
            raise HostServiceError(f"Host-service cutover state has unknown phase {state.get('phase')!r}.")
        self._require_caddy_running()
        old_container = state["old_container"]
        if not self.transport.container_exists(old_container):
            raise HostServiceError(f"Cannot undo cutover: old container {old_container} does not exist.")
        self._require_data_dir()
        unit = self.layout.unit_name(self.role)
        try:
            self.transport.stop_service(unit)
        except Exception as exc:  # noqa: BLE001
            raise HostServiceError(f"Cutover undo failed stopping/disabling {unit}: {exc}") from None
        try:
            apply_route_plan(self.transport, plan, use_cutover=False)
        except Exception as exc:  # noqa: BLE001
            raise HostServiceError(
                f"Cutover undo failed restoring previous routes: {exc}; {unit} is stopped; retry cutover --undo"
            ) from None
        try:
            self.transport.start_container(old_container)
            self._verify_old_container(plan, state)
        except Exception as exc:  # noqa: BLE001
            raise HostServiceError(
                f"Cutover undo failed starting/verifying {old_container}: {exc}; "
                "previous routes restored; retry cutover --undo"
            ) from None
        updated = {**state, "phase": "undone", "updated_at": cutover_now()}
        self.states.write(updated)
        self._log(f"✅ Restored Factory Backend {self.role} to {old_container} container path.")
        active = (self.m._read_state() or {}).get("active")
        return self.states.result(updated, action="cutover-undo", unchanged=False, active=active)

    def _verify_undone(self, state: dict[str, Any], plan: RoutePlan) -> None:
        unit = self.layout.unit_name(self.role)
        if self.transport.service_active(unit):
            raise HostServiceError(
                f"Cutover is recorded undone but {unit} is active; refusing conflicting state."
            )
        old_container = state["old_container"]
        if not self.transport.container_exists(old_container) or not self.transport.container_running(old_container):
            raise HostServiceError(
                f"Cutover is recorded undone but {old_container} is not running; refusing conflicting state."
            )
        for item in plan.files:
            current = self.transport.read_file(item.absolute)
            if current != item.previous:
                raise HostServiceError(
                    f"Cutover is recorded undone but route {item.absolute} does not match the container route."
                )
        self._verify_old_container(plan, state)

    # -- rollback / verification --------------------------------------------------------------------------
    def _restore_container_path(self, state: dict[str, Any], plan: RoutePlan) -> list[str]:
        errors: list[str] = []
        old_container = state["old_container"]
        unit = self.layout.unit_name(self.role)
        unit_stopped = False
        try:
            self.transport.stop_service(unit)
            unit_stopped = True
        except Exception as exc:  # noqa: BLE001
            errors.append(f"stopping/disabling {unit} failed: {exc}")
            try:
                unit_stopped = not self.transport.service_active(unit)
            except Exception as check_exc:  # noqa: BLE001
                errors.append(f"checking {unit} after failed stop failed: {check_exc}")
        if not unit_stopped:
            errors.append(f"{unit} remained active, so {old_container} was not started")
            return errors
        routes_restored = True
        try:
            apply_route_plan(self.transport, plan, use_cutover=False)
        except Exception as exc:  # noqa: BLE001
            routes_restored = False
            errors.append(f"restoring the previous routes failed: {exc}")
        try:
            self.transport.start_container(old_container)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"starting {old_container} failed: {exc}")
            return errors
        if routes_restored:
            try:
                self._verify_old_container(plan, state)
            except Exception as exc:  # noqa: BLE001
                errors.append(f"verifying restored {old_container} failed: {exc}")
        elif not self.transport.container_running(old_container):
            errors.append(f"restored {old_container} is not running")
        return errors

    def _verify_old_container(self, plan: RoutePlan, state: dict[str, Any]) -> None:
        old_container = state["old_container"]
        if not self.transport.container_running(old_container):
            raise HostServiceError(f"Old container {old_container} is not running.")
        self._verify_routed(plan.origins, stack_env_path(self.role), expected_commit=None)

    def _verify_routed(self, origins: tuple[str, ...], env_file: str, *, expected_commit: str | None) -> None:
        for origin in origins:
            last_error = ""
            verified = False
            for attempt in range(self.m._verify_attempts):
                try:
                    result = self.transport.verify_origin(origin, env_file)
                except HostServiceError as exc:
                    last_error = str(exc)
                    result = None
                if result is not None:
                    health = result.get("health") or {}
                    version = result.get("version") or {}
                    commit = version.get("commit")
                    if health.get("status") == "ok" and health.get("app") == "factory-backend":
                        if expected_commit is None and isinstance(commit, str) and commit.strip():
                            verified = True
                        elif expected_commit is not None and commit == expected_commit:
                            verified = True
                        else:
                            last_error = (
                                f"/api/version reports commit {commit!r}, expected {expected_commit!r}."
                                if expected_commit is not None
                                else "/api/version reports no release commit."
                            )
                    else:
                        last_error = "health check did not report status ok for factory-backend."
                if verified:
                    break
                if attempt + 1 < self.m._verify_attempts:
                    self.m._sleep(self.m._verify_interval)
            if not verified:
                raise HostServiceError(
                    f"Host-service routed verification failed for {origin} after "
                    f"{self.m._verify_attempts} attempt(s): {last_error}"
                )

    # -- preflight and configuration ----------------------------------------------------------------------
    def _base_domain(self) -> str:
        try:
            return resolve_apps_base_domain(None, dotenv=dict(self.env_map))
        except ValueError as exc:
            raise HostServiceError(f"Cutover preflight failed: {exc}") from None

    def _credentials(self) -> dict[str, str]:
        try:
            return resolve_deploy_credentials(
                self.m._factory_root, self.env_map, staging=self.role == "staging",
            )
        except (ValueError, RuntimeError) as exc:
            raise HostServiceError(f"Cutover preflight failed: {exc}") from None

    def _render_configuration(
        self, entry: Mapping[str, Any], base_domain: str, creds: Mapping[str, str]
    ) -> None:
        try:
            env = build_host_service_env(
                self.m._factory_root,
                self.env_map,
                role=self.role,
                version=entry["version"],
                commit=entry["commit"],
                base_domain=base_domain,
                username=creds["WEB_UI_USERNAME"],
                password=creds["WEB_UI_PASSWORD"],
                layout=self.layout,
            )
            serialize_dotenv(env)
            render_unit(
                self.role,
                layout=self.layout,
                bind_address=entry["bind_address"],
                port=entry["port"],
            )
        except (ValueError, RuntimeError) as exc:
            raise HostServiceError(f"Cutover preflight failed: {exc}") from None

    def _resolve_release(
        self, version: str | None, commit: str | None, host_state: dict[str, Any] | None
    ) -> tuple[Any, dict[str, Any]]:
        active = (host_state or {}).get("active") or {}
        baseline = active.get("version") if active else None
        release = self.m._resolve_release(version, commit, baseline)
        try:
            entry = self.m._release_entry(release)
        except (ValueError, RuntimeError) as exc:
            raise HostServiceError(f"Cutover preflight failed: {exc}") from None
        assert_not_data_path(entry["release_dir"], self.layout, self.role)
        same_active = bool(
            active
            and active.get("version") == entry["version"]
            and active.get("commit") == entry["commit"]
        )
        if not same_active:
            retained = [item for item in (active, (host_state or {}).get("previous")) if item]
            if any(item.get("release_dir") == entry["release_dir"] for item in retained):
                raise HostServiceError(
                    f"Release directory {entry['release_dir']} is retained by the host service; refusing to overwrite it."
                )
            if self.transport.directory_exists(entry["release_dir"]):
                raise HostServiceError(
                    f"Release directory {entry['release_dir']} already exists; refusing cutover."
                )
        with self.m._source_directory(release) as source:
            self.m._validate_release_source(source)
        return release, entry

    def _require_caddy_running(self) -> None:
        if not self.transport.container_running(DEFAULT_CADDY_CONTAINER):
            raise HostServiceError(
                f"Caddy container '{DEFAULT_CADDY_CONTAINER}' is not running or missing. "
                "Run 'modal-sandbox infra caddy --bootstrap --wildcard' first."
            )

    def _require_data_dir(self) -> None:
        data_dir = self.layout.data_dir(self.role)
        if not self.transport.directory_exists(data_dir):
            raise HostServiceError(
                f"Cutover requires the existing {self.role} data directory {data_dir}."
            )


__all__ = ["HostServiceCutover"]
