"""Read a running sandbox's T3 Code favorites and sync them into the Orchestration Spec.

Modal stores T3 Code settings at ``/root/.t3/userdata/settings.json``; Docker Cloud stores them at
``/sandbox/.t3/userdata/settings.json``. Both are read through the existing sandbox exec handle
pattern, compared with the saved Orchestration Spec ``t3.favorites``, and on confirmation replaced
through the existing validation/store path. Nothing is written inside any sandbox (ADR 0155
decision 8: a save changes defaults for new sandboxes and never pushes to running ones).
"""
from __future__ import annotations

from collections import Counter
import json
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field, ValidationError

from ._models import T3Favorite

MODAL_SETTINGS_PATH = "/root/.t3/userdata/settings.json"
# Matches sandbox.docker._access.T3_BASE_DIR ("/sandbox/.t3").
DOCKER_SETTINGS_PATH = "/sandbox/.t3/userdata/settings.json"
PROBE_TIMEOUT_SECS = 20

# Runs inside the sandbox as `python3 -c` with the settings path in argv[1]. Read-only: one file read, JSON to stdout.
_READ_SETTINGS_SCRIPT = r"""
import json, sys

path = sys.argv[1]
try:
    with open(path, "r", encoding="utf-8") as handle:
        text = handle.read()
except FileNotFoundError:
    print(json.dumps({"present": False, "text": None, "error": None}))
except (OSError, UnicodeDecodeError) as exc:
    print(json.dumps({"present": True, "text": None, "error": str(exc)}))
else:
    print(json.dumps({"present": True, "text": text, "error": None}))
""".strip()


class T3FavoritesDiff(BaseModel):
    removed: list[T3Favorite] = Field(default_factory=list)
    added: list[T3Favorite] = Field(default_factory=list)
    reordered: bool = False
    identical: bool = True


class SandboxT3FavoritesResponse(BaseModel):
    sandbox_id: str
    available: bool
    reason: str | None = None
    favorites: list[T3Favorite] | None = None
    saved: list[T3Favorite] = Field(default_factory=list)
    diff: T3FavoritesDiff = Field(default_factory=T3FavoritesDiff)
    t3_state: str = "following"


t3_favorites_router = APIRouter(tags=["t3-favorites"])


def _store():
    from sandbox.apps._store import get_default_store
    return get_default_store()


def _backend(sandbox_id: str) -> str:
    from sandbox.sandbox_backend import sandbox_backend
    return sandbox_backend(_store(), sandbox_id)


def _handle(sandbox_id: str, profile: str | None, backend: str) -> Any:
    """The exec handle of the sandbox's own backend: a Docker Cloud sandbox, else its Modal sandbox."""
    if backend == "docker":
        from sandbox.docker._access import DockerSandbox
        from sandbox.docker._errors import DockerError, DockerNotFound

        try:
            return DockerSandbox(sandbox_id)
        except DockerNotFound as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except DockerError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
    from sandbox.lifecycle import lookup_sandbox

    sb, _, error_msg = lookup_sandbox(sandbox_id, profile=profile)
    if sb is None:
        raise HTTPException(status_code=404, detail=error_msg or f"Sandbox '{sandbox_id}' not found.")
    return sb


def _favorite_key(entry: dict[str, str]) -> tuple[str, str]:
    return entry["provider"], entry["model"]


def _normalize_favorites(value: list[Any]) -> list[dict[str, str]]:
    """Keep only valid ``{provider, model}`` entries; unrecognized extra keys are never carried into the spec."""
    favorites: list[dict[str, str]] = []
    for index, entry in enumerate(value):
        if not isinstance(entry, dict):
            raise ValueError(f"entry {index + 1} must be an object with provider and model")
        provider, model = entry.get("provider"), entry.get("model")
        if not isinstance(provider, str) or not isinstance(model, str) or not provider.strip() or not model.strip():
            raise ValueError(f"entry {index + 1} needs string provider and model values")
        try:
            favorite = T3Favorite.model_validate({"provider": provider, "model": model})
        except ValidationError as exc:
            raise ValueError(f"entry {index + 1} is not a valid T3 favorite") from exc
        favorites.append(favorite.model_dump(mode="json"))
    return favorites


def parse_favorites(text: str, path: str = MODAL_SETTINGS_PATH) -> list[dict[str, str]]:
    """Parse T3 Code settings text and return its validated favorites list in saved order."""
    try:
        document = json.loads(text)
    except ValueError as exc:
        raise ValueError(f"{path} is not valid JSON.") from exc
    if not isinstance(document, dict):
        raise ValueError(f"{path} is not a JSON object.")
    raw = document.get("favorites", [])
    if not isinstance(raw, list):
        raise ValueError(f"{path} favorites must be a list of {{provider, model}} entries.")
    try:
        return _normalize_favorites(raw)
    except ValueError as exc:
        raise ValueError(f"{path} favorites are malformed: {exc}.") from exc


def _read_settings_text(sb: Any, path: str) -> tuple[str | None, str | None]:
    proc = sb.exec("python3", "-c", _READ_SETTINGS_SCRIPT, path, timeout=PROBE_TIMEOUT_SECS)
    code = proc.wait()
    out = proc.stdout.read() or ""
    err = proc.stderr.read() or ""
    if code != 0:
        detail = (err.strip() or out.strip() or f"exit status {code}")[-500:]
        return None, f"Could not read {path} from the sandbox: {detail}"
    try:
        data = json.loads(out)
    except ValueError:
        return None, f"Reading {path} from the sandbox returned no readable result."
    if not isinstance(data, dict):
        return None, f"Reading {path} from the sandbox returned no readable result."
    if not data.get("present"):
        return None, f"{path} is not present in the sandbox yet."
    if data.get("error"):
        return None, f"{path} is unreadable: {data['error']}"
    text = data.get("text")
    if not isinstance(text, str):
        return None, f"{path} could not be read as text."
    return text, None


def read_sandbox_favorites(
    sandbox_id: str, profile: str | None = None,
) -> tuple[list[dict[str, str]] | None, str | None]:
    """Read T3 Code favorites from a running sandbox, returning ``(favorites, reason)``. Read-only."""
    backend = _backend(sandbox_id)
    if backend not in ("modal", "docker"):
        return None, "T3Code favorites can be synced only from running Modal and Docker Cloud sandboxes."
    try:
        sb = _handle(sandbox_id, profile, backend)
    except HTTPException:
        raise
    except Exception as exc:
        return None, f"Could not reach the sandbox ({type(exc).__name__})"
    path = DOCKER_SETTINGS_PATH if backend == "docker" else MODAL_SETTINGS_PATH
    try:
        if sb.poll() is not None:
            return None, "Sandbox is not running."
        text, error = _read_settings_text(sb, path)
    except Exception as exc:
        return None, f"Could not reach the sandbox ({type(exc).__name__})"
    if error:
        return None, error
    try:
        return parse_favorites(text, path), None
    except ValueError as exc:
        return None, str(exc)


def diff_favorites(
    saved: list[dict[str, str]], sandbox: list[dict[str, str]],
) -> T3FavoritesDiff:
    """Compare saved and sandbox favorites by entry, preserving each side's order for removed and added entries."""
    sandbox_remaining = Counter(_favorite_key(entry) for entry in sandbox)
    removed = []
    for entry in saved:
        key = _favorite_key(entry)
        if sandbox_remaining[key] > 0:
            sandbox_remaining[key] -= 1
        else:
            removed.append(entry)
    saved_remaining = Counter(_favorite_key(entry) for entry in saved)
    added = []
    for entry in sandbox:
        key = _favorite_key(entry)
        if saved_remaining[key] > 0:
            saved_remaining[key] -= 1
        else:
            added.append(entry)
    identical = list(saved) == list(sandbox)
    return T3FavoritesDiff(
        removed=removed,
        added=added,
        reordered=not removed and not added and not identical,
        identical=identical,
    )


def _saved_favorites(effective: dict[str, Any]) -> list[dict[str, str]]:
    return [T3Favorite.model_validate(entry).model_dump(mode="json") for entry in effective["t3"].get("favorites", [])]


def _response(
    sandbox_id: str,
    favorites: list[dict[str, str]] | None,
    reason: str | None,
    saved: list[dict[str, str]],
    t3_state: str,
) -> SandboxT3FavoritesResponse:
    return SandboxT3FavoritesResponse(
        sandbox_id=sandbox_id,
        available=favorites is not None,
        reason=reason,
        favorites=favorites,
        saved=saved,
        diff=diff_favorites(saved, favorites) if favorites is not None else T3FavoritesDiff(),
        t3_state=t3_state,
    )


@t3_favorites_router.get("/api/sandboxes/{sandbox_id}/t3-favorites", response_model=SandboxT3FavoritesResponse)
def api_get_sandbox_t3_favorites(
    sandbox_id: str,
    profile: str | None = Query(None, description="Owning profile name"),
) -> SandboxT3FavoritesResponse:
    """Read a running Modal or Docker Cloud sandbox's T3Code favorites and compare them with the saved spec."""
    effective, statuses = _store().get_agent_config()
    saved = _saved_favorites(effective)
    favorites, reason = read_sandbox_favorites(sandbox_id, profile=profile)
    return _response(sandbox_id, favorites, reason, saved, statuses["t3"]["state"])


@t3_favorites_router.post("/api/sandboxes/{sandbox_id}/t3-favorites/sync", response_model=SandboxT3FavoritesResponse)
def api_sync_sandbox_t3_favorites(
    sandbox_id: str,
    profile: str | None = Query(None, description="Owning profile name"),
) -> SandboxT3FavoritesResponse:
    """Replace saved Orchestration Spec ``t3.favorites`` with the running sandbox's list. Writes nothing to the sandbox."""
    favorites, reason = read_sandbox_favorites(sandbox_id, profile=profile)
    if favorites is None:
        raise HTTPException(status_code=409, detail=reason or "The sandbox's T3Code favorites could not be read.")
    store = _store()
    effective, _ = store.get_agent_config()
    section = {**effective["t3"], "favorites": favorites}
    try:
        updated, statuses = store.save_agent_config({"t3": section})
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    saved = _saved_favorites(updated)
    return _response(sandbox_id, favorites, None, saved, statuses["t3"]["state"])
