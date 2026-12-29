"""Persisted cutover state, validation, and result shape for role host-service cutovers (ADR 0248)."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timezone
import json
from typing import Any

from ._paths import HostServiceLayout, assert_not_data_path
from ._transport import HostServiceError

CUTOVER_SCHEMA_VERSION = 1
CUTOVER_PHASES = {"in-progress", "complete", "undone"}


def cutover_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


class CutoverStateStore:
    """Owns the 0600 `<root>/<role>/cutover.json` file and its schema; never inside a data directory."""

    def __init__(self, *, transport: Any, layout: HostServiceLayout, role: str) -> None:
        self._transport = transport
        self._layout = layout
        self._role = role
        self.path = layout.cutover_state_path(role)

    def read(self) -> dict[str, Any] | None:
        raw = self._transport.read_file(self.path)
        if raw is None or not raw.strip():
            return None
        try:
            state = json.loads(raw)
        except ValueError:
            raise HostServiceError(f"Host-service cutover state is invalid JSON: {self.path}") from None
        if not isinstance(state, dict) or state.get("role") != self._role:
            raise HostServiceError(
                f"Host-service cutover state does not describe role {self._role}: {self.path}"
            )
        return state

    def write(self, state: Mapping[str, Any]) -> None:
        assert_not_data_path(self.path, self._layout, self._role)
        content = json.dumps(dict(state), indent=2, sort_keys=True) + "\n"
        self._transport.write_file(self.path, content, mode="0600")

    def remove(self) -> None:
        assert_not_data_path(self.path, self._layout, self._role)
        self._transport.remove_file(self.path)

    def validate(self, state: Mapping[str, Any]) -> None:
        if state.get("schema_version") != CUTOVER_SCHEMA_VERSION:
            raise HostServiceError("Host-service cutover state has an unsupported schema version.")
        if state.get("role") != self._role:
            raise HostServiceError("Host-service cutover state does not describe this role.")
        if state.get("phase") not in CUTOVER_PHASES:
            raise HostServiceError("Host-service cutover state has an invalid phase.")
        target = state.get("target")
        if not isinstance(target, dict) or not all(
            target.get(key) for key in ("version", "commit", "env_file", "bind_address", "port")
        ):
            raise HostServiceError("Host-service cutover state has no valid target release.")
        if not state.get("base_domain") or not state.get("old_container") or not state.get("old_upstream"):
            raise HostServiceError("Host-service cutover state is incomplete.")
        if not state.get("new_upstream") or not state.get("origins"):
            raise HostServiceError("Host-service cutover state is incomplete.")
        if not isinstance(state.get("routes"), list) or not state["routes"]:
            raise HostServiceError("Host-service cutover state has no saved route files.")

    def result(
        self,
        state: Mapping[str, Any],
        *,
        action: str,
        unchanged: bool,
        active: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        target = state.get("target") or {}
        routes = state.get("routes") or []
        return {
            "action": action,
            "role": self._role,
            "unchanged": unchanged,
            "phase": state.get("phase"),
            "target": dict(target),
            "old_container": state.get("old_container"),
            "old_upstream": state.get("old_upstream"),
            "new_upstream": state.get("new_upstream"),
            "routes": [item["relative"] for item in routes if isinstance(item, dict) and "relative" in item],
            "origins": list(state.get("origins") or []),
            "service_root": self._layout.root,
            "service_dir": self._layout.role_dir(self._role),
            "unit_path": self._layout.unit_path(self._role),
            "service_name": self._layout.unit_name(self._role),
            "bind_address": target.get("bind_address"),
            "port": target.get("port"),
            "active": dict(active) if active else None,
        }


__all__ = ["CUTOVER_PHASES", "CUTOVER_SCHEMA_VERSION", "CutoverStateStore", "cutover_now"]
