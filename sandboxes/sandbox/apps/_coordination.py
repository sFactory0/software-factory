"""Factory state transitions; executed inside serialized SQLite write transactions."""

from datetime import datetime, timezone

from ._models import (
    DEFAULT_APP_BASE_PORT, RESUMABLE_STEPS, FactoryAppRecord, LaunchRequestRecord, LaunchStatus, LaunchStatusResponse,
    utc_now_iso,
)


def _stale(timestamp: str | None, seconds: float) -> bool:
    try:
        parsed = datetime.fromisoformat(timestamp or "")
    except ValueError:
        return True
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - parsed).total_seconds() >= seconds


class StateTransitions:
    """Owns claims, fencing, reservations and failure disposition behind the store interface.

    Storage primitives are private collaborators on FactoryStateStore. Its reentrant
    lock and BEGIN IMMEDIATE transactions serialize all state transitions.
    No cloud provisioning or sandbox calls may execute while a transition holds the lock.
    """

    def assert_request_active(self, app_id: str, request_id: str) -> None:
        app = self.get_app(app_id, reload=False)
        if app is None or app.latest_request_id != request_id:
            raise RuntimeError(f"Launch Request '{request_id}' was superseded or deleted.")

    def claim_launch_execution(self, request_id: str) -> bool:
        with self._tx():
            launch = self.get_launch(request_id)
            if launch is None:
                raise KeyError(request_id)
            self.assert_request_active(launch.app_id, request_id)
            if launch.status in ("ready", "failed"):
                return False
            # The launch worker has a hard 600-second lifetime. A dead worker's
            # request can be redelivered after that lifetime plus a safety margin.
            if launch.execution_started_at and not _stale(launch.execution_started_at, 660):
                return False
            self.update_launch(request_id, execution_started_at=utc_now_iso())
            return True

    def record_launch_stage(self, request_id: str, status: LaunchStatus, label: str, **details) -> LaunchRequestRecord:
        def advance(current):
            if status != "failed":
                self.assert_request_active(current.app_id, request_id)
            return current.with_stage(status, label, **details)
        return self.modify_launch(request_id, advance)

    def complete_launch_request(self, app_id: str, request_id: str, updates: dict) -> LaunchStatusResponse:
        with self._tx() as conn:
            current = self._db_get_app(conn, app_id)
            if current is None or current.latest_request_id != request_id:
                raise RuntimeError(f"Launch Request '{request_id}' was superseded or deleted.")
            launch = self._db_get_launch(conn, request_id)
            if launch is None:
                raise RuntimeError("Launch Request was deleted before completion.")
            now = utc_now_iso()
            app = current.model_copy(update={**updates, "status": "ready", "failed_step": None,
                                             "last_error": None, "updated_at": now})
            launch = launch.with_stage(
                "ready", "Ready", log_lines=[f"Ready: {app.chat_url}"],
            ).model_copy(update={"updated_at": now})
            self._db_put_app(conn, app)
            self._db_put_launch(conn, launch)
            return LaunchStatusResponse(request=launch, app=app)

    def append_launch_logs(self, request_id: str, lines: list[str]) -> LaunchRequestRecord:
        return self.modify_launch(request_id, lambda cur: cur.with_appended_logs(lines))

    def delete_apps_for_sandbox(self, sandbox_id: str | None, *, keep_provisioning: bool = False) -> int:
        """Deletes Factory Apps (and launches) bound to a terminated sandbox_id and forgets its Sandbox Features."""
        if not sandbox_id:
            return 0
        with self._tx():
            self.delete_sandbox_features(sandbox_id)
            deleted = 0
            for app in self.list_apps():
                if app.sandbox_id != sandbox_id:
                    continue
                if keep_provisioning and app.status == "provisioning":
                    continue
                if self.delete_app(app.app_id):
                    deleted += 1
            return deleted

    def reserve_dev_port(self, sandbox_id: str, *, request_id: str, skip: frozenset[int] = frozenset()) -> int:
        """Reserves the next dev port (3001+) on a sandbox, skipping ports already listening inside it."""
        with self._tx() as conn:
            launch = self._db_get_launch(conn, request_id)
            if launch is None:
                raise RuntimeError("Launch Request was deleted before port reservation.")
            self.assert_request_active(launch.app_id, request_id)
            app = self._db_get_app(conn, launch.app_id)
            assert app is not None
            if app.sandbox_id == sandbox_id and app.dev_port is not None:
                return app.dev_port
            used = [a.dev_port for a in self.list_apps() if a.sandbox_id == sandbox_id and a.dev_port is not None]
            port = max(used, default=DEFAULT_APP_BASE_PORT - 1) + 1
            while port in skip:
                port += 1
            self._db_put_app(conn, app.model_copy(update={"sandbox_id": sandbox_id, "dev_port": port, "updated_at": utc_now_iso()}))
            return port

    def fail_launch_request(self, app: FactoryAppRecord, launch: LaunchRequestRecord, *,
                            current_step: str, sandbox_id: str | None, t3_url: str | None,
                            error: str) -> tuple[LaunchStatusResponse, bool]:
        """Marks a Launch Request failed; True means the sandbox it created should be terminated."""
        with self._tx() as conn:
            current_app = self._db_get_app(conn, app.app_id)
            active = current_app is not None and current_app.latest_request_id == launch.request_id
            preserve = active and current_step in RESUMABLE_STEPS and bool(sandbox_id and t3_url)
            stored_launch = self._db_get_launch(conn, launch.request_id)
            created = stored_launch is not None and stored_launch.created_sandbox_id == sandbox_id
            published = stored_launch is not None and stored_launch.published_sandbox_id == sandbox_id
            shared = published or any(a.app_id != app.app_id and a.sandbox_id == sandbox_id for a in self.list_apps())
            terminate = bool(sandbox_id and created and not preserve and not shared)
            updated_app = self.update_app_if_current_request(
                app.app_id, launch.request_id, status="failed", failed_step=current_step,
                sandbox_id=sandbox_id if preserve else None, last_error=error,
            )
            try:
                updated_launch = self.record_launch_stage(
                    launch.request_id, "failed", "Launch failed", error=error,
                    failed_step=current_step, log_lines=[f"Error ({current_step}): {error}"],
                )
            except KeyError:
                updated_launch = launch.with_stage("failed", "Launch failed", error=error, failed_step=current_step)
            return LaunchStatusResponse(request=updated_launch, app=updated_app or current_app), terminate
