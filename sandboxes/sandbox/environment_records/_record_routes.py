"""Low-level repository environment record API and the one-time Central Config Store import."""

from __future__ import annotations

import base64
import binascii
from pathlib import PurePosixPath

from fastapi import APIRouter, HTTPException, Query, Request, status
from pydantic import BaseModel

from sandbox._auth import sandbox_scope
from sandbox.config_store import (
    CentralConfigStore,
    ConfigStoreError,
    ConfigStoreHTTPError,
)
from sandbox import secrets_store
from sandbox.environment_records._record_store import default_project_record_store
from sandbox.secrets_store import _records as secrets_store_records
from sandbox.env_store import (
    fetch_vault_env_bundle,
    fetch_vault_git_identity,
    resolve_age_key,
    resolve_gh_org,
    resolve_gh_token,
)
from sandbox.factory_records import default_config_record_store
from sandbox.staging_env import is_staging_env_name

router = APIRouter(tags=["environment-records"])

_REMOVED_RECORD_NAMES = frozenset({"features.yml", "comparison.yml", "vercel.yml"})


class RecordWritePayload(BaseModel):
    content: str
    expected_sha: str | None = None


class RecordDeletePayload(BaseModel):
    expected_sha: str


class RetireEnvPayload(BaseModel):
    repository: str


def _store():
    return default_project_record_store()


def _deny() -> None:
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="This sandbox credential cannot access that environment record.",
    )


def _retired_path(parts: tuple[str, ...]) -> bool:
    return any(part in _REMOVED_RECORD_NAMES for part in parts)


def _scope_parts(request: Request) -> tuple[object, tuple[str, ...]] | None:
    scope = sandbox_scope(request)
    if scope is None:
        return None
    if not scope.allows("project-records"):
        _deny()
    return scope, ()


def _only_environment_paths() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="Only repository environment records are served here.",
    )


def _validated_record_parts(path: str) -> tuple[str, ...]:
    parts = PurePosixPath(path).parts
    if len(parts) < 3 or parts[0] != "env" or _retired_path(parts):
        raise _only_environment_paths()
    return parts


def _validated_directory_parts(directory: str) -> tuple[str, ...]:
    parts = PurePosixPath(directory).parts
    if not parts or parts[0] != "env" or _retired_path(parts):
        raise _only_environment_paths()
    return parts


def _validated_repository(repository: str) -> str:
    clean = repository.strip()
    if not clean or "/" in clean or "\\" in clean or clean in (".", ".."):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A single repository name is required.",
        )
    return clean


def _record_parts(request: Request, path: str) -> tuple[object, tuple[str, ...]] | None:
    resolved = _scope_parts(request)
    if resolved is None:
        _validated_record_parts(path)
        return None
    scope = resolved[0]
    parts = PurePosixPath(path).parts
    if (
        len(parts) < 3
        or parts[0] != "env"
        or parts[1] != scope.repository_name
        or _retired_path(parts)
    ):
        _deny()
    return scope, parts


def _directory_parts(request: Request, directory: str) -> tuple[object, tuple[str, ...]] | None:
    resolved = _scope_parts(request)
    if resolved is None:
        _validated_directory_parts(directory)
        return None
    scope = resolved[0]
    parts = PurePosixPath(directory).parts
    if not parts or parts[0] != "env" or _retired_path(parts):
        _deny()
    if len(parts) >= 2 and parts[1] != scope.repository_name:
        _deny()
    return scope, parts


def _visible(scope, path: str) -> bool:
    parts = PurePosixPath(path).parts
    return len(parts) >= 2 and parts[0] == "env" and parts[1] == scope.repository_name


def _operator_only(request: Request) -> None:
    if sandbox_scope(request) is not None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Dashboard authentication required",
        )


def _error(exc: Exception) -> HTTPException:
    if isinstance(exc, secrets_store_records.RecordError):
        return HTTPException(status_code=exc.status, detail=exc.detail)
    if isinstance(exc, ConfigStoreHTTPError):
        return HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Environment record changed."
        )
    if isinstance(exc, ConfigStoreError):
        return HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Environment record store request failed ({type(exc).__name__}).",
        )
    return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@router.get("/api/project-records")
def list_records(request: Request, directory: str = Query(...)) -> dict:
    resolved = _directory_parts(request, directory)
    try:
        entries = _store().list_directory(directory)
    except Exception as exc:  # noqa: BLE001 - map every store failure to one API error
        raise _error(exc) from None
    if resolved is not None:
        scope, parts = resolved
        if len(parts) == 1:
            entries = [
                entry
                for entry in entries
                if entry.get("type") == "dir" and entry.get("name") == scope.repository_name
            ]
    return {"entries": entries}


@router.get("/api/project-records/tree")
def list_record_tree(request: Request) -> dict:
    try:
        entries = _store().list_tree()
    except Exception as exc:  # noqa: BLE001 - map every store failure to one API error
        raise _error(exc) from None
    scope = sandbox_scope(request)
    if scope is not None:
        if not scope.allows("project-records"):
            _deny()
        entries = [entry for entry in entries if _visible(scope, str(entry.get("path") or ""))]
    return {"entries": entries}


_GIT_IDENTITY_KEYS = ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL")


def _own_repository(request: Request, requested: str | None) -> str:
    """The credential's own repository. Only a repository-scoped sandbox credential reads a bundle (ADR 0208)."""
    resolved = _scope_parts(request)
    if resolved is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="A repository-scoped sandbox credential is required to read an environment bundle.",
        )
    own = resolved[0].repository_name
    if requested is not None and requested != own:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This sandbox credential cannot read the bundle of that repository.",
        )
    return own


def _bundle_payload(bundle: dict, identity: dict) -> dict:
    """The launch bundle as JSON. Each file's plaintext is base64-encoded, as the record read route encodes it."""
    return {
        "env_map_content": bundle.get("env_map_content"),
        "mappings": [
            [source, dest] for source, dest in bundle.get("mappings", []) if not is_staging_env_name(source)
        ],
        "files": {
            name: base64.b64encode(content.encode("utf-8")).decode("ascii")
            for name, content in bundle.get("files", {}).items()
            if not is_staging_env_name(name)
        },
        "git_identity": {key: identity[key] for key in _GIT_IDENTITY_KEYS if identity.get(key)},
    }


@router.get("/api/project-records/bundle")
def read_project_bundle(request: Request, repository: str | None = Query(default=None)) -> dict:
    """The sandbox's own repository bundle, decrypted on the Factory Host (ADR 0208).

    The bundle always belongs to the credential's repository. A ``repository`` that names another one is
    refused with 403; it never selects the bundle. Staging Credentials are never included (ADR 0136).
    This route must stay declared before the catch-all record read below.
    """
    own = _own_repository(request, repository)
    host_key = resolve_age_key()
    if host_key is None and not secrets_store.enabled():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The Factory Host holds no configuration-store age key.",
        )
    try:
        # The explicit host key keeps this route on the local decrypt path, whatever the process environment says.
        bundle = fetch_vault_env_bundle(repo_name=own, age_key=host_key)
    except Exception as exc:  # noqa: BLE001 - one error for every decryption or store failure
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Project bundle could not be read ({type(exc).__name__}).",
        ) from None
    if bundle is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project bundle was not found.")
    try:
        identity = fetch_vault_git_identity(repo_name=own, age_key=host_key) or {}
    except Exception:  # noqa: BLE001 - a damaged git.env does not block the environment files, as in pull-repo-env
        identity = {}
    return _bundle_payload(bundle, identity)


@router.get("/api/project-records/{path:path}")
def read_record(request: Request, path: str) -> dict:
    _record_parts(request, path)
    try:
        stored = _store().read(path)
    except Exception as exc:  # noqa: BLE001 - map every store failure to one API error
        raise _error(exc) from None
    if stored is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Environment record was not found.",
        )
    return {
        "path": stored.path,
        "sha": stored.sha,
        "content": base64.b64encode(stored.content).decode("ascii"),
    }


@router.put("/api/project-records/{path:path}", status_code=status.HTTP_200_OK)
def write_record(request: Request, path: str, payload: RecordWritePayload) -> dict:
    _record_parts(request, path)
    try:
        content = base64.b64decode(payload.content.encode("ascii"), validate=True)
    except (ValueError, binascii.Error):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Record content is not valid base64.",
        ) from None
    try:
        stored = _store().write(
            path, content, "Write environment record", expected_sha=payload.expected_sha
        )
    except Exception as exc:  # noqa: BLE001 - map every store failure to one API error
        raise _error(exc) from None
    return {"path": stored.path, "sha": stored.sha, "size": len(content)}


@router.delete(
    "/api/project-records/{path:path}", status_code=status.HTTP_204_NO_CONTENT
)
def delete_record(request: Request, path: str, payload: RecordDeletePayload) -> None:
    _record_parts(request, path)
    try:
        _store().delete(path, payload.expected_sha, "Delete environment record")
    except Exception as exc:  # noqa: BLE001 - map every store failure to one API error
        raise _error(exc) from None


@router.post("/api/project-records/retire-env")
def retire_env_records(request: Request, payload: RetireEnvPayload) -> dict:
    """Deletes one repository's env rows after the Secrets Store holds each one (ADR 0241).

    Agent Sessions may call this one repository at a time after cutover step 2 passes; sandbox
    credentials remain refused.
    """
    if sandbox_scope(request) is not None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="A sandbox credential cannot retire environment records.")
    if not secrets_store.enabled():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="The Secrets Store is not enabled.")
    repository = _validated_repository(payload.repository)
    store = _store()
    prefix = f"env/{repository}/"
    paths = [
        entry["path"]
        for entry in store.list_tree()
        if entry.get("type") == "blob" and str(entry.get("path", "")).startswith(prefix)
    ]
    try:
        return secrets_store_records.retire_env_records(
            repository, paths, store_read=store.read_legacy, store_delete=store.delete_legacy
        )
    except secrets_store_records.RecordError as exc:
        raise _error(exc) from None


@router.post("/api/project-records/import")
def import_records(request: Request) -> dict:
    _operator_only(request)
    owner, token = resolve_gh_org(), resolve_gh_token()
    if not owner or not token:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The Central Config Store is not configured.",
        )
    config = CentralConfigStore(owner, token)
    try:
        report = _store().import_from(config)
        # The Factory Config Store's Raw Notes and pinned key come from the same GitHub repository (ADR 0211).
        config_report = default_config_record_store().import_from(config)
        imported = report.imported + config_report.imported
        skipped = report.skipped + config_report.skipped
        conflicts = [*report.conflicts, *config_report.conflicts]
    except Exception as exc:  # noqa: BLE001 - map every store failure to one API error
        raise _error(exc) from None
    return {"imported": imported, "skipped": skipped, "conflicts": conflicts}
