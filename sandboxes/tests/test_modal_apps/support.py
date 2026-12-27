"""Shared helpers for Modal Apps tests."""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any

from sandbox.provider_snapshots import ProviderSnapshotStore

PROFILES = {
    "alpha": {"token_id": "ak-alpha", "token_secret": "as-alpha", "environment": "main"},
    "beta": {"token_id": "ak-beta", "token_secret": "as-beta", "environment": "dev"},
}


def store(tmp_path) -> ProviderSnapshotStore:
    return ProviderSnapshotStore(tmp_path / "factory.db")


class FakeClient:
    def __init__(self, name: str) -> None:
        self.name = name


class FakeApp:
    def __init__(
        self,
        app_id: str,
        *,
        name: str | None = "app",
        description: str = "App description",
        state: str = "deployed",
        created_at: datetime | None = None,
        deployed_at: datetime | None = None,
        functions: int = 2,
        servers: int = 1,
    ) -> None:
        self.app_id = app_id
        self.name = name
        lifecycle = SimpleNamespace(
            state=SimpleNamespace(value=state),
            created_at=created_at,
            deployed_at=deployed_at,
        )
        self.info_value = SimpleNamespace(
            app_id=app_id,
            description=description,
            lifecycle=lifecycle,
            functions={f"fn-{i}": f"fu-{i}" for i in range(functions)},
            servers={f"srv-{i}": f"se-{i}" for i in range(servers)},
        )
        self.info_calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

    def info(self, *args: Any, **kwargs: Any):
        self.info_calls.append((args, kwargs))
        if args or kwargs:
            raise AssertionError("App.info() must use cached info without refresh arguments")
        return self.info_value


def app_row(app_id: str, name: str = "app", *, error: str | None = None) -> dict[str, Any]:
    return {
        "app_id": app_id,
        "name": name,
        "state": "deployed",
        "created_at": "2026-12-01T00:00:00+00:00",
        "deployed_at": "2026-12-02T00:00:00+00:00",
        "functions_count": 1,
        "servers_count": 1,
        "error": error,
    }


def save_snapshot(
    snapshots: ProviderSnapshotStore,
    profile: str,
    environment: str,
    apps: list[dict[str, Any]],
    refreshed_at: str = "2026-12-27T09:00:00+00:00",
) -> dict[str, Any]:
    from sandbox.modal_apps import DATASET, scope_for

    return snapshots.save_success(DATASET, scope_for(profile, environment), {"apps": apps}, refreshed_at)


def utc(hour: int = 10) -> datetime:
    return datetime(2026, 12, 27, hour, 0, 0, tzinfo=timezone.utc)
