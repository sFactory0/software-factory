"""Install, update, verify, and roll back the Factory Backend host service (ADR 0248)."""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from datetime import datetime, timezone
import json
from pathlib import Path
import tempfile
import time
from typing import Any

from sandbox.app_deploy._config import serialize_dotenv
from sandbox.backend_addresses import (
    host_service_bind_address,
    host_service_port,
    host_service_role,
)
from sandbox.caddy_wildcard import resolve_apps_base_domain
from sandbox.dashboard_stack_deploy import resolve_deploy_credentials
from sandbox.release_channel import ReleaseChannelError, release_channel

from ._env import build_host_service_env
from ._lock import (
    HostLockError,
    LOCK_FILENAME,
    lock_agreement_problem,
    validate_lock_file,
)
from ._paths import HostServiceLayout, assert_not_data_path, release_id
from ._render import render_unit
from ._transport import HostServiceError, SshHost

STATE_SCHEMA_VERSION = 1


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


class HostServiceManager:
    """Coordinates host-service release files and service activation through a transport.

    State records only the active and retained previous release pointers needed for rollback. It is
    not an accepted-deployment record, deployment job, or waiting checkpoint (ADR 0248).
    """

    def __init__(
        self,
        *,
        transport: SshHost,
        factory_root: Path,
        env_map: Mapping[str, str],
        role: str,
        channel: Any | None = None,
        layout: HostServiceLayout | None = None,
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], None] = time.sleep,
        verify_attempts: int = 30,
        verify_interval: float = 2.0,
        verify_images: bool = True,
        log_cb: Callable[[str], None] | None = None,
    ) -> None:
        self._transport = transport
        self._factory_root = Path(factory_root)
        self._env_map = dict(env_map)
        self._role = host_service_role(role)
        self._channel = channel
        self._layout = layout or HostServiceLayout.from_values(self._env_map)
        self._clock = clock
        self._sleep = sleep
        if verify_attempts < 1:
            raise ValueError("verify_attempts must be at least 1.")
        self._verify_attempts = verify_attempts
        self._verify_interval = verify_interval
        self._verify_images = verify_images
        self._log = log_cb or (lambda _message: None)

    # -- public operations --------------------------------------------------------------------------------
    def install(self, *, version: str | None = None, commit: str | None = None) -> dict[str, Any]:
        state = self._read_state()
        if state and state.get("active"):
            raise HostServiceError(
                f"Factory Backend host service for {self._role} is already installed; use update."
            )
        return self._deploy(action="install", version=version, commit=commit, state=state)

    def update(self, *, version: str | None = None, commit: str | None = None) -> dict[str, Any]:
        state = self._read_state()
        if not state or not state.get("active"):
            raise HostServiceError(
                f"Factory Backend host service for {self._role} is not installed; run install first."
            )
        return self._deploy(action="update", version=version, commit=commit, state=state)

    def rollback(self) -> dict[str, Any]:
        state = self._read_state()
        if not state or not state.get("active") or not state.get("previous"):
            raise HostServiceError(
                f"Factory Backend host service for {self._role} has no previous release to restore."
            )
        active = state["active"]
        previous = state["previous"]
        previous_unit = self._unit_for_entry(previous)
        try:
            self._activate_entry(previous, previous_unit)
            self._verify_entry(previous)
        except Exception as exc:  # noqa: BLE001 - restore and report both failures
            self._log(f"❌ Rollback to {previous.get('version')} failed; restoring {active.get('version')}.")
            errors = [str(exc)]
            try:
                self._activate_entry(active, self._unit_for_entry(active))
                self._verify_entry(active)
                errors.append("the active release was restored")
            except Exception as restore_exc:  # noqa: BLE001
                errors.append(f"restoring the active release failed: {restore_exc}")
            raise HostServiceError("Host-service rollback failed: " + "; ".join(errors)) from None
        new_state = {
            **state,
            "active": previous,
            "previous": active,
            "updated_at": _now(),
        }
        self._write_state(new_state)
        self._record_applied_entry(previous)
        self._log(f"✅ Restored Factory Backend host service {self._role} release {previous.get('version')}.")
        return self._result("rollback", new_state)

    def status(self) -> dict[str, Any]:
        state = self._read_state()
        if state is None:
            return {
                "role": self._role,
                "installed": False,
                "active": None,
                "previous": None,
                "service_root": self._layout.root,
                "service_dir": self._layout.role_dir(self._role),
                "unit_path": self._layout.unit_path(self._role),
                "service_name": self._layout.unit_name(self._role),
                "bind_address": host_service_bind_address(self._env_map),
                "port": host_service_port(self._role, self._env_map),
            }
        active = state.get("active") or {}
        payload = {**state, "installed": True, **self._layout_fields(active)}
        return payload

    def cutover(
        self, *, version: str | None = None, commit: str | None = None, undo: bool = False
    ) -> dict[str, Any]:
        from ._cutover import HostServiceCutover

        return HostServiceCutover(self).run(version=version, commit=commit, undo=undo)

    # -- deployment flow ----------------------------------------------------------------------------------
    def _deploy(
        self, *, action: str, version: str | None, commit: str | None, state: dict[str, Any] | None
    ) -> dict[str, Any]:
        old_active = (state or {}).get("active")
        baseline = old_active.get("version") if old_active else None
        release = self._resolve_release(version, commit, baseline)
        entry = self._release_entry(release)
        if old_active and (
            old_active.get("version") == entry["version"]
            and old_active.get("commit") == entry["commit"]
        ):
            self._log(f"Factory Backend host service {self._role} is already at {entry['version']}.")
            return self._result(action, state or {}, unchanged=True)
        retained = [item for item in (old_active, (state or {}).get("previous")) if item]
        if any(item.get("release_dir") == entry["release_dir"] for item in retained):
            raise HostServiceError(
                f"Release directory {entry['release_dir']} is retained by the host service; refusing to overwrite it."
            )
        assert_not_data_path(entry["release_dir"], self._layout, self._role)
        base = resolve_apps_base_domain(None, dotenv=self._env_map)
        creds = resolve_deploy_credentials(self._factory_root, self._env_map, staging=self._role == "staging")
        env = build_host_service_env(
            self._factory_root,
            self._env_map,
            role=self._role,
            version=entry["version"],
            commit=entry["commit"],
            base_domain=base,
            username=creds["WEB_UI_USERNAME"],
            password=creds["WEB_UI_PASSWORD"],
            layout=self._layout,
        )
        unit_text = render_unit(
            self._role,
            layout=self._layout,
            bind_address=entry["bind_address"],
            port=entry["port"],
        )
        activation_started = False
        upload_state = {"created": False}
        try:
            with self._source_directory(release) as source:
                self._prepare_release(source, entry, serialize_dotenv(env), unit_text, upload_state)
            activation_started = True
            self._activate_entry(entry, unit_text)
            self._verify_entry(entry)
        except Exception as exc:  # noqa: BLE001 - roll back on any install, health, or verify failure
            if not activation_started and not upload_state["created"]:
                raise
            self._fail_deployment(
                action=action,
                entry=entry,
                old_active=old_active,
                state=state,
                activation_started=activation_started,
                upload_created=upload_state["created"],
                original=exc,
            )
            raise AssertionError("unreachable") from None
        new_state = {
            "schema_version": STATE_SCHEMA_VERSION,
            "role": self._role,
            "active": entry,
            "previous": old_active,
            "updated_at": _now(),
        }
        self._write_state(new_state)
        channel = self._effective_channel()
        if hasattr(channel, "record_applied"):
            channel.record_applied(release)
        self._log(f"✅ Installed Factory Backend host service {self._role} release {entry['version']}.")
        return self._result(action, new_state)

    def _validate_release_source(self, source: Path) -> None:
        lock_path = source / LOCK_FILENAME
        if not lock_path.is_file():
            raise HostServiceError(
                "The Official Release source archive has no requirements-host.lock; "
                "host-service installation is refused rather than using unpinned requirements."
            )
        try:
            validate_lock_file(lock_path)
        except HostLockError as exc:
            raise HostServiceError(str(exc)) from None
        pyproject = source / "pyproject.toml"
        if not pyproject.is_file():
            raise HostServiceError(
                "The Official Release source archive has no pyproject.toml; "
                "host-service lock agreement cannot be verified."
            )
        problem = lock_agreement_problem(lock_path, pyproject)
        if problem:
            raise HostServiceError(problem)

    def _prepare_release(
        self,
        source: Path,
        entry: dict[str, Any],
        env_text: str,
        unit_text: str,
        upload_state: dict[str, bool],
    ) -> None:
        self._validate_release_source(source)
        self._transport.upload_directory(source, entry["release_dir"])
        upload_state["created"] = True
        self._transport.write_file(entry["env_file"], env_text, mode="0600")
        self._transport.write_file(entry["unit_file"], unit_text, mode="0644")
        self._transport.install_environment(entry["release_dir"])

    def _activate_entry(self, entry: dict[str, Any], unit_text: str) -> None:
        self._transport.write_file(self._layout.unit_path(self._role), unit_text, mode="0644")
        self._transport.activate_release(self._layout.role_dir(self._role), entry["release_id"])
        self._transport.daemon_reload()
        self._transport.enable_service(self._layout.unit_name(self._role))
        self._transport.restart_service(self._layout.unit_name(self._role))

    def _verify_entry(self, entry: dict[str, Any]) -> None:
        last_error = ""
        for attempt in range(self._verify_attempts):
            try:
                address = f"{entry['bind_address']}:{entry['port']}"
                result = self._transport.verify_backend(address, entry["env_file"])
            except HostServiceError as exc:
                last_error = str(exc)
                result = None
            if result is not None:
                health = result.get("health") or {}
                version = result.get("version") or {}
                if health.get("status") == "ok" and health.get("app") == "factory-backend":
                    if version.get("commit") == entry["commit"]:
                        return
                    last_error = (
                        f"/api/version reports commit {version.get('commit')!r}, expected {entry['commit']}."
                    )
                else:
                    last_error = "health check did not report status ok for factory-backend."
            if attempt + 1 < self._verify_attempts:
                self._sleep(self._verify_interval)
        raise HostServiceError(
            f"Factory Backend host service {self._role} failed verification after "
            f"{self._verify_attempts} attempt(s): {last_error}"
        )

    def _fail_deployment(
        self,
        *,
        action: str,
        entry: dict[str, Any],
        old_active: dict[str, Any] | None,
        state: dict[str, Any] | None,
        activation_started: bool,
        upload_created: bool,
        original: Exception,
    ) -> None:
        errors = [str(original)]
        target_removable = True
        removed_previous_activation = False
        if activation_started and old_active:
            self._log(f"❌ {action} failed; restoring previous release {old_active.get('version')}.")
            try:
                self._activate_entry(old_active, self._unit_for_entry(old_active))
                self._verify_entry(old_active)
                removed_previous_activation = True
                errors.append("previous release restored")
            except Exception as restore_exc:  # noqa: BLE001
                target_removable = False
                errors.append(f"restoring previous release failed: {restore_exc}")
        elif activation_started and old_active is None:
            self._log(f"❌ {action} failed; removing the failed fresh install.")
            try:
                self._transport.stop_service(self._layout.unit_name(self._role))
                self._transport.remove_tree(self._layout.unit_path(self._role))
                self._transport.remove_tree(self._layout.current_link(self._role))
            except Exception as cleanup_exc:  # noqa: BLE001
                target_removable = False
                errors.append(f"cleanup after failed install failed: {cleanup_exc}")
        retained = [item for item in (old_active, (state or {}).get("previous")) if item]
        if upload_created and target_removable and not any(
            item.get("release_dir") == entry["release_dir"] for item in retained
        ):
            try:
                assert_not_data_path(entry["release_dir"], self._layout, self._role)
                self._transport.remove_tree(entry["release_dir"])
                errors.append("failed release directory removed")
            except Exception as cleanup_exc:  # noqa: BLE001
                errors.append(f"removing failed release failed: {cleanup_exc}")
        if removed_previous_activation:
            self._log(f"   ✓ Restored previous release {old_active.get('version')}.")
        raise HostServiceError(f"Host-service {action} failed: " + "; ".join(errors)) from None

    # -- release resolution, state, and shared helpers ----------------------------------------------------
    def _effective_channel(self):
        return self._channel if self._channel is not None else release_channel(self._env_map)

    def _resolve_release(self, version: str | None, commit: str | None, baseline: str | None):
        channel = self._effective_channel()
        current = baseline if baseline else channel.applied_version()
        clean_version = (version or "").strip() or None
        clean_commit = (commit or "").strip().lower() or None
        if clean_version:
            try:
                return channel.resolve(
                    version=clean_version,
                    verify_images=self._verify_images,
                    current_version=current,
                )
            except ReleaseChannelError:
                if not clean_commit:
                    raise
        if clean_commit:
            return channel.resolve(
                commit=clean_commit,
                verify_images=self._verify_images,
                current_version=current,
            )
        return channel.resolve(verify_images=self._verify_images, current_version=current)

    def _release_entry(self, release: Any) -> dict[str, Any]:
        manifest = release.manifest
        rid = release_id(manifest.version, manifest.commit)
        release_dir = self._layout.release_dir(self._role, rid)
        return {
            "release_id": rid,
            "version": manifest.version,
            "commit": manifest.commit,
            "release_tag": manifest.release_tag,
            "manifest_url": getattr(release, "manifest_url", "") or "",
            "fingerprint": getattr(release, "fingerprint", "") or "",
            "release_dir": release_dir,
            "env_file": f"{release_dir}/.env",
            "unit_file": f"{release_dir}/factory-backend.service",
            "bind_address": host_service_bind_address(self._env_map),
            "port": host_service_port(self._role, self._env_map),
        }

    @contextmanager
    def _source_directory(self, release: Any) -> Iterator[Path]:
        with tempfile.TemporaryDirectory(prefix="factory-host-service-") as temporary:
            source = Path(temporary) / "source"
            self._effective_channel().fetch_source(release, source)
            yield source

    def _unit_for_entry(self, entry: dict[str, Any]) -> str:
        unit_file = entry.get("unit_file")
        if unit_file:
            current = self._transport.read_file(str(unit_file))
            if current:
                return current
        return render_unit(
            self._role,
            layout=self._layout,
            bind_address=str(entry.get("bind_address") or host_service_bind_address(self._env_map)),
            port=int(entry.get("port") or host_service_port(self._role, self._env_map)),
        )

    def _record_applied_entry(self, entry: dict[str, Any]) -> None:
        channel = self._effective_channel()
        record = getattr(channel, "record_applied_fields", None)
        if not callable(record):
            raise HostServiceError("The release channel cannot record the rolled-back applied release.")
        record(
            version=entry["version"],
            commit=entry["commit"],
            release_tag=entry.get("release_tag") or entry["version"],
            manifest_url=entry.get("manifest_url") or getattr(channel, "manifest_url", ""),
            fingerprint=entry.get("fingerprint") or "",
        )

    def _read_state(self) -> dict[str, Any] | None:
        raw = self._transport.read_file(self._layout.state_path(self._role))
        if raw is None or not raw.strip():
            return None
        try:
            state = json.loads(raw)
        except ValueError:
            raise HostServiceError(
                f"Host-service state file is invalid JSON: {self._layout.state_path(self._role)}"
            ) from None
        if not isinstance(state, dict) or state.get("role") != self._role:
            raise HostServiceError(
                f"Host-service state file does not describe role {self._role}: {self._layout.state_path(self._role)}"
            )
        return state

    def _write_state(self, state: dict[str, Any]) -> None:
        path = self._layout.state_path(self._role)
        assert_not_data_path(path, self._layout, self._role)
        content = json.dumps(state, indent=2, sort_keys=True) + "\n"
        self._transport.write_file(path, content, mode="0600")

    def _layout_fields(self, active: dict[str, Any]) -> dict[str, Any]:
        return {
            "service_root": self._layout.root,
            "service_dir": self._layout.role_dir(self._role),
            "unit_path": self._layout.unit_path(self._role),
            "service_name": self._layout.unit_name(self._role),
            "bind_address": active.get("bind_address") or host_service_bind_address(self._env_map),
            "port": active.get("port") or host_service_port(self._role, self._env_map),
        }

    def _result(self, action: str, state: dict[str, Any], *, unchanged: bool = False) -> dict[str, Any]:
        active = state.get("active") or {}
        return {
            "action": action,
            "role": self._role,
            "unchanged": unchanged,
            "active": state.get("active"),
            "previous": state.get("previous"),
            **self._layout_fields(active),
        }


__all__ = ["HostServiceError", "HostServiceManager", "STATE_SCHEMA_VERSION"]
