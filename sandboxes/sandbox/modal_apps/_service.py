"""Saved live Modal Apps snapshots, explicit Profile refresh, and stop cleanup."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any

from sandbox.apps._models import utc_now_iso
from sandbox.provider_snapshots import ProviderSnapshotStore, Snapshot, SnapshotError, SnapshotService

DATASET = "modal-apps"
MAX_STOP_WORKERS = 6
MAX_NAME_LENGTH = 200

CONFIG_ERROR = "Modal Profiles could not be read, so Modal Apps are unavailable."
FETCH_ERROR = "Modal Apps could not be refreshed. Try again."
STOP_ERROR = "The App could not be stopped. Try again."
CLIENT_ERROR = "Modal could not be reached. Try again."
UNAVAILABLE_ERROR = "Modal Apps are temporarily unavailable."
UNKNOWN_PROFILE_ERROR = "Unknown Modal Profile."
PROFILE_VALIDATION_ERROR = "Send the Profile name as a non-empty string."
PROFILE_LENGTH_ERROR = "The Profile name is too long."
APP_IDS_VALIDATION_ERROR = "Send app_ids as a non-empty list of App IDs."
APP_ID_VALIDATION_ERROR = "Each App ID must be a non-empty string."
APP_ID_LENGTH_ERROR = "An App ID is too long."


class ModalAppsError(RuntimeError):
    """A Modal Apps operation cannot proceed; the message is fixed text safe to return."""

    def __init__(self, message: str, *, status: int = 503) -> None:
        super().__init__(message)
        self.status = status


def _load_profiles() -> Mapping[str, Any]:
    from sandbox.profiles import load_profiles_config

    return load_profiles_config()


def _client_for_profile(profile: str) -> Any:
    from sandbox.profiles import get_client_for_profile

    return get_client_for_profile(profile)


def _list_live_apps(environment: str, client: Any) -> list[Any]:
    import modal

    return list(modal.Environment.from_name(environment, client=client).apps.list())


def _stop_live_app(app_id: str, client: Any) -> None:
    import modal

    app = modal.App._new_remote("", app_id, "", client)
    app.stop(client=client)


def environment_of(profile_config: Any) -> str:
    """The Profile's configured Modal Environment, defaulting to ``main``."""
    if isinstance(profile_config, Mapping):
        value = profile_config.get("environment") or "main"
        if isinstance(value, str) and value.strip():
            return value
    return "main"


def scope_for(profile: str, environment: str) -> str:
    """One scope per Profile and Environment, so reuse of a name cannot read another Environment's snapshot."""
    return f"profile:{profile}|environment:{environment}"


def _iso(value: Any) -> str | None:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).isoformat()
    if isinstance(value, str) and value.strip():
        return value
    return None


def _count(value: Any) -> int:
    return len(value) if isinstance(value, (Mapping, list, tuple, set)) else 0


def _app_row(app: Any) -> dict[str, Any]:
    """Map one live Modal App and its cached ``App.info()`` without making another RPC."""
    info = app.info()
    lifecycle = getattr(info, "lifecycle", None)
    raw_state = getattr(lifecycle, "state", None)
    state = getattr(raw_state, "value", raw_state)
    app_id = str(getattr(app, "app_id", None) or getattr(info, "app_id", None) or "")
    name = getattr(app, "name", None) or getattr(info, "description", None) or app_id
    created = getattr(lifecycle, "created_at", None) or getattr(info, "created_at", None)
    deployed = getattr(lifecycle, "deployed_at", None) or getattr(info, "deployed_at", None)
    return {
        "app_id": app_id,
        "name": str(name),
        "state": str(state) if state is not None else "unknown",
        "created_at": _iso(created),
        "deployed_at": _iso(deployed),
        "functions_count": _count(getattr(info, "functions", None)),
        "servers_count": _count(getattr(info, "servers", None)),
        "error": None,
    }


def validated_stop_args(profile: Any, app_ids: Any) -> tuple[str, list[str]]:
    if not isinstance(profile, str) or not profile.strip():
        raise ModalAppsError(PROFILE_VALIDATION_ERROR, status=422)
    clean_profile = profile.strip()
    if len(clean_profile) > MAX_NAME_LENGTH:
        raise ModalAppsError(PROFILE_LENGTH_ERROR, status=422)
    if not isinstance(app_ids, list) or not app_ids:
        raise ModalAppsError(APP_IDS_VALIDATION_ERROR, status=422)
    clean_ids: list[str] = []
    seen: set[str] = set()
    for item in app_ids:
        if not isinstance(item, str) or not item.strip():
            raise ModalAppsError(APP_ID_VALIDATION_ERROR, status=422)
        clean = item.strip()
        if len(clean) > MAX_NAME_LENGTH:
            raise ModalAppsError(APP_ID_LENGTH_ERROR, status=422)
        if clean not in seen:
            seen.add(clean)
            clean_ids.append(clean)
    return clean_profile, clean_ids


class ModalAppsService:
    """Read saved live-App snapshots; only refresh and stop contact Modal."""

    dataset = DATASET

    def __init__(
        self,
        snapshots: ProviderSnapshotStore,
        *,
        profiles: Callable[[], Mapping[str, Any]] | None = None,
        client_for_profile: Callable[[str], Any] | None = None,
        list_apps: Callable[[str, Any], list[Any]] | None = None,
        stop_app: Callable[[str, Any], None] | None = None,
        clock: Callable[[], str] | None = None,
    ) -> None:
        self.snapshots = snapshots
        self._profiles = profiles or _load_profiles
        self._client_for_profile = client_for_profile or _client_for_profile
        self._list_apps = list_apps or _list_live_apps
        self._stop_app = stop_app or _stop_live_app
        self._clock = clock or utc_now_iso
        self._reader = SnapshotService(snapshots, self.dataset, self._unreadable_fetch, clock=self._clock)

    def _unreadable_fetch(self, scope: str) -> dict[str, Any]:
        # SnapshotService.read never calls fetch; a read-only service cannot produce data for a writer path.
        raise SnapshotError(FETCH_ERROR)

    def _configured_profiles(self) -> Mapping[str, Any]:
        try:
            profiles = self._profiles()
        except Exception:
            raise ModalAppsError(CONFIG_ERROR, status=503) from None
        if not isinstance(profiles, Mapping):
            raise ModalAppsError(CONFIG_ERROR, status=503)
        return profiles

    @staticmethod
    def _group(profile: str, environment: str, saved: Snapshot) -> dict[str, Any]:
        apps: list[dict[str, Any]] = []
        if saved.available and isinstance(saved.data, dict) and isinstance(saved.data.get("apps"), list):
            apps = [dict(app) for app in saved.data["apps"] if isinstance(app, dict)]
        return {
            "profile": profile,
            "environment": environment,
            "available": bool(saved.available),
            "apps": apps,
            "refreshed_at": saved.refreshed_at,
            "attempted_at": saved.attempted_at,
            "error": saved.error,
        }

    def view(self) -> dict[str, Any]:
        """The saved live-App snapshots for every configured Profile; never contacts Modal."""
        profiles = self._configured_profiles()
        groups = []
        for name, data in profiles.items():
            profile = str(name)
            environment = environment_of(data)
            saved = self._reader.read(scope_for(profile, environment))
            groups.append(self._group(profile, environment, saved))
        return {"groups": groups}

    def refresh(self) -> dict[str, Any]:
        """List each configured Profile's live Apps once and save its snapshot; failures keep prior data."""
        profiles = self._configured_profiles()
        groups = []
        for name, data in profiles.items():
            profile = str(name)
            environment = environment_of(data)
            scope = scope_for(profile, environment)
            service = SnapshotService(
                self.snapshots,
                self.dataset,
                lambda _scope, p=profile, e=environment: self._fetch_profile(p, e),
                clock=self._clock,
            )
            saved = service.refresh(scope)
            groups.append(self._group(profile, environment, saved))
        return {"groups": groups}

    def _fetch_profile(self, profile: str, environment: str) -> dict[str, Any]:
        try:
            client = self._client_for_profile(profile)
            apps = list(self._list_apps(environment, client))
            rows = [_app_row(app) for app in apps]
        except Exception:
            # Never persist or return a provider exception: it may carry credentials or response contents.
            raise SnapshotError(FETCH_ERROR) from None
        return {"apps": rows}

    def stop(self, profile: Any, app_ids: Any) -> dict[str, Any]:
        """Stop each requested App once in one Profile, updating only the saved snapshot on success."""
        clean_profile, clean_ids = validated_stop_args(profile, app_ids)
        profiles = self._configured_profiles()
        if clean_profile not in profiles:
            raise ModalAppsError(UNKNOWN_PROFILE_ERROR, status=404)
        environment = environment_of(profiles[clean_profile])
        try:
            client = self._client_for_profile(clean_profile)
        except Exception:
            raise ModalAppsError(CLIENT_ERROR, status=503) from None
        try:
            results = self._stop_apps(clean_ids, client)
        except Exception:
            raise ModalAppsError(UNAVAILABLE_ERROR, status=503) from None
        try:
            self._record_stop_results(clean_profile, environment, results)
            groups = []
            for name, data in profiles.items():
                profile = str(name)
                environment = environment_of(data)
                saved = self._reader.read(scope_for(profile, environment))
                groups.append(self._group(profile, environment, saved))
        except ModalAppsError:
            raise
        except Exception:
            raise ModalAppsError(UNAVAILABLE_ERROR, status=503) from None
        return {"profile": clean_profile, "results": results, "groups": groups}

    def _stop_apps(self, app_ids: list[str], client: Any) -> list[dict[str, Any]]:
        def stop_one(app_id: str) -> dict[str, Any]:
            try:
                self._stop_app(app_id, client)
            except Exception:
                return {"app_id": app_id, "ok": False, "error": STOP_ERROR}
            return {"app_id": app_id, "ok": True, "error": None}

        if len(app_ids) == 1:
            return [stop_one(app_ids[0])]
        workers = min(MAX_STOP_WORKERS, len(app_ids))
        with ThreadPoolExecutor(max_workers=workers) as executor:
            return list(executor.map(stop_one, app_ids))

    def _record_stop_results(self, profile: str, environment: str, results: list[dict[str, Any]]) -> None:
        scope = scope_for(profile, environment)
        saved = self._reader.read(scope)
        if not saved.available or not isinstance(saved.data, dict):
            return
        payload = dict(saved.data)
        existing = payload.get("apps")
        apps = [dict(app) for app in existing if isinstance(app, dict)] if isinstance(existing, list) else []
        succeeded = {result["app_id"] for result in results if result["ok"]}
        failed = {result["app_id"]: result["error"] for result in results if not result["ok"]}
        updated = []
        for app in apps:
            app_id = app.get("app_id")
            if app_id in succeeded:
                continue
            if app_id in failed:
                app["error"] = failed[app_id]
            updated.append(app)
        payload["apps"] = updated
        self.snapshots.update_payload(self.dataset, scope, payload)


def default_service() -> ModalAppsService:
    from sandbox.apps._store import get_default_store

    return ModalAppsService(ProviderSnapshotStore(get_default_store().database))
