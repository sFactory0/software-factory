"""HTTP surface of the Secrets Store API (ADR 0241).

Operator routes sit under /api and take the shared Basic login; the Vercel-hosted Secrets Dashboard calls
them through its server routes. The launch bundle sits under /internal and takes the Factory Backend's
bearer token. Key material leaves only through the generate route, with a no-store response.
"""

from __future__ import annotations

import base64
import binascii
from dataclasses import asdict
import time
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import BaseModel, Field

from sandbox.factory_db import FactoryDatabase

from secrets_store_api import _archive, _envfile
from secrets_store_api import _grants
from secrets_store_api._auth import bundle_caller, operator_actor
from secrets_store_api._crypto import KeyFileError, decrypt
from secrets_store_api._envfile import remove_value, set_value, variable_name
from secrets_store_api._keyring import KeyNotActive, KeyRing
from secrets_store_api._rotation import (
    PENDING_TTL_SECONDS,
    BackupRequired,
    KeyAlreadyActive,
    PendingKeyError,
    PendingKeys,
    RotationFailed,
    RotationIncomplete,
    activate,
    rotate,
)
from secrets_store_api._schema import TEXT_VIEWABLE_KINDS, InvalidName, record_kind, repository_id
from secrets_store_api._settings import Settings
from secrets_store_api._store import RecordNotFound, RevisionConflict, SecretsStore

MAX_RECORD_BYTES = 256 * 1024
NO_STORE = {"Cache-Control": "no-store"}


class RecordBody(BaseModel):
    content: str = Field(max_length=MAX_RECORD_BYTES)
    expected_revision: int | None = None


class RevealBody(BaseModel):
    name: str = Field(min_length=1, max_length=256)


class RecipientBody(BaseModel):
    recipient: str = Field(min_length=1, max_length=200)


class CiphertextBody(BaseModel):
    ciphertext_b64: str = Field(min_length=1, max_length=2 * MAX_RECORD_BYTES)
    expected_revision: int | None = None
    actor: str = Field(default="factory-backend", min_length=1, max_length=120)


class VariableBody(BaseModel):
    value: str = Field(max_length=8192)
    expected_revision: int = Field(ge=1)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    store = SecretsStore(FactoryDatabase(settings.database_path))
    keyring = KeyRing(settings.key_path)
    pending = PendingKeys()
    app = FastAPI(title="Secrets Store API", docs_url=None, redoc_url=None, openapi_url=None)

    def operator(request: Request) -> str:
        return operator_actor(request, settings)

    def plaintext_of(repository: str, kind: str, name: str) -> str:
        with keyring.lock:
            stored = store.get(repository, kind, name)
            if stored is None:
                raise RecordNotFound(name)
            return decrypt(stored.ciphertext, keyring.identity).decode("utf-8")

    def problem(status: int, message: str) -> JSONResponse:
        return JSONResponse({"detail": message}, status_code=status)

    @app.exception_handler(RevisionConflict)
    def _revision_conflict(_: Request, exc: RevisionConflict) -> JSONResponse:
        body = {"detail": str(exc), "current_revision": exc.current}
        return JSONResponse(body, status_code=409)

    @app.exception_handler(RecordNotFound)
    def _not_found(_: Request, exc: RecordNotFound) -> JSONResponse:
        return problem(404, "No such record.")

    @app.exception_handler(InvalidName)
    def _invalid_name(_: Request, exc: InvalidName) -> JSONResponse:
        return problem(400, str(exc))

    @app.exception_handler(KeyNotActive)
    def _key_not_active(_: Request, exc: KeyNotActive) -> JSONResponse:
        return problem(409, str(exc))

    @app.exception_handler(KeyAlreadyActive)
    def _key_already_active(_: Request, exc: KeyAlreadyActive) -> JSONResponse:
        return problem(409, str(exc))

    @app.exception_handler(PendingKeyError)
    def _pending_key(_: Request, exc: PendingKeyError) -> JSONResponse:
        return problem(409, str(exc))

    @app.exception_handler(RotationFailed)
    def _rotation_failed(_: Request, exc: RotationFailed) -> JSONResponse:
        return problem(409, str(exc))

    @app.exception_handler(RotationIncomplete)
    def _rotation_incomplete(_: Request, exc: RotationIncomplete) -> JSONResponse:
        return problem(500, str(exc))

    @app.exception_handler(BackupRequired)
    def _backup_required(_: Request, exc: BackupRequired) -> JSONResponse:
        return problem(409, str(exc))

    @app.exception_handler(KeyFileError)
    def _key_file(_: Request, exc: KeyFileError) -> JSONResponse:
        return problem(500, str(exc))

    @app.get("/health")
    def health() -> dict[str, Any]:
        # The recipient is public: the Factory Backend encrypts sandbox-written env files to it.
        recipient = keyring.recipient if keyring.active else None
        return {"status": "ok", "active_key": keyring.active, "recipient": recipient}

    @app.get("/api/repositories")
    def list_repositories(_: str = Depends(operator)) -> dict[str, Any]:
        rows = store.list_repositories()
        return {"repositories": [{"repository": name, "counts": counts} for name, counts in rows]}

    @app.get("/api/repositories/{owner}/{repo}/records")
    def list_records(owner: str, repo: str, _: str = Depends(operator)) -> dict[str, Any]:
        repository = repository_id(owner, repo)
        records: list[dict[str, Any]] = []
        for meta in store.list_records(repository):
            entry: dict[str, Any] = {
                "kind": meta.kind,
                "name": meta.name,
                "revision": meta.revision,
                "updated_at": meta.updated_at,
            }
            if meta.kind == "env":
                # Names only: a value leaves the store through the reveal route, one variable at a time.
                entry["variables"] = sorted(_envfile.parse(plaintext_of(repository, meta.kind, meta.name)))
            records.append(entry)
        return {"repository": repository, "records": records}

    @app.get("/api/repositories/{owner}/{repo}/records/{kind}/{name}")
    def read_text_record(owner: str, repo: str, kind: str, name: str, _: str = Depends(operator)) -> dict[str, Any]:
        repository = repository_id(owner, repo)
        record_kind(kind)
        if kind not in TEXT_VIEWABLE_KINDS:
            raise HTTPException(status_code=400, detail="Env, file and mapped secrets are not shown whole.")
        stored = store.get(repository, kind, name)
        if stored is None:
            raise RecordNotFound(name)
        content = plaintext_of(repository, kind, name)
        return {"kind": kind, "name": name, "revision": stored.revision, "content": content}

    @app.put("/api/repositories/{owner}/{repo}/records/{kind}/{name}")
    def write_record(owner: str, repo: str, kind: str, name: str, body: RecordBody, actor: str = Depends(operator)) -> dict[str, Any]:
        repository = repository_id(owner, repo)
        record_kind(kind)
        plaintext = body.content.encode("utf-8")
        if len(plaintext) > MAX_RECORD_BYTES:
            raise HTTPException(status_code=413, detail="The record is larger than 256 KiB.")
        with keyring.lock:
            revision = store.write(
                repository,
                kind,
                name,
                plaintext,
                recipient=keyring.recipient,
                expected_revision=body.expected_revision,
                actor=actor,
            )
        return {"revision": revision}

    @app.delete("/api/repositories/{owner}/{repo}/records/{kind}/{name}")
    def delete_record(
        owner: str,
        repo: str,
        kind: str,
        name: str,
        expected_revision: int = Query(ge=1),
        actor: str = Depends(operator),
    ) -> dict[str, Any]:
        repository = repository_id(owner, repo)
        store.delete(repository, kind, name, expected_revision=expected_revision, actor=actor)
        return {"deleted": True}

    @app.post("/api/repositories/{owner}/{repo}/env/{name}/reveal")
    def reveal_variable(owner: str, repo: str, name: str, body: RevealBody, actor: str = Depends(operator)) -> JSONResponse:
        repository = repository_id(owner, repo)
        with keyring.lock:
            values = _envfile.parse(plaintext_of(repository, "env", name))
            if body.name not in values:
                raise HTTPException(status_code=404, detail="No such variable in this file.")
            store.log("reveal", actor, repository=repository, kind="env", name=name, detail=f"variable {body.name}")
        return JSONResponse({"name": body.name, "value": values[body.name]}, headers=NO_STORE)

    @app.put("/api/repositories/{owner}/{repo}/env/{name}/variables/{variable}")
    def set_variable(
        owner: str, repo: str, name: str, variable: str, body: VariableBody, actor: str = Depends(operator)
    ) -> dict[str, Any]:
        repository = repository_id(owner, repo)
        variable_name(variable)
        with keyring.lock:
            current = plaintext_of(repository, "env", name)
            revision = store.write(
                repository,
                "env",
                name,
                set_value(current, variable, body.value).encode("utf-8"),
                recipient=keyring.recipient,
                expected_revision=body.expected_revision,
                actor=actor,
                action="set",
                detail=f"variable {variable}",
            )
        return {"revision": revision}

    @app.delete("/api/repositories/{owner}/{repo}/env/{name}/variables/{variable}")
    def unset_variable(
        owner: str,
        repo: str,
        name: str,
        variable: str,
        expected_revision: int = Query(ge=1),
        actor: str = Depends(operator),
    ) -> dict[str, Any]:
        repository = repository_id(owner, repo)
        variable_name(variable)
        with keyring.lock:
            stored = store.get(repository, "env", name)
            if stored is None:
                raise RecordNotFound(name)
            remaining, removed = remove_value(decrypt(stored.ciphertext, keyring.identity).decode("utf-8"), variable)
            if not removed:
                raise HTTPException(status_code=404, detail="No such variable in this file.")
            revision = store.write(
                repository,
                "env",
                name,
                remaining.encode("utf-8"),
                recipient=keyring.recipient,
                expected_revision=expected_revision,
                actor=actor,
                action="unset",
                detail=f"variable {variable}",
            )
        return {"revision": revision}

    @app.post("/api/backup-grant")
    def mint_backup_grant(_: str = Depends(operator)) -> dict[str, Any]:
        if not settings.grant_secret:
            raise HTTPException(status_code=500, detail="The backup grant secret is not configured.")
        token = _grants.mint(settings.grant_secret, method="GET", path=_grants.BACKUP_PATH, now=time.time())
        return {"grant": token, "path": _grants.BACKUP_PATH, "expires_in_seconds": _grants.GRANT_TTL_SECONDS}

    @app.get("/api/changes")
    def list_changes(limit: int = Query(default=100, ge=1, le=500), _: str = Depends(operator)) -> dict[str, Any]:
        return {"changes": [asdict(entry) for entry in store.changes(limit)]}

    @app.post("/api/keys/pending")
    def generate_key(_: str = Depends(operator)) -> JSONResponse:
        recipient, private_key = pending.generate()
        body = {"recipient": recipient, "private_key": private_key, "expires_in_seconds": PENDING_TTL_SECONDS}
        return JSONResponse(body, headers=NO_STORE)

    @app.post("/api/keys/activate")
    def activate_key(body: RecipientBody, actor: str = Depends(operator)) -> dict[str, Any]:
        activate(store, keyring, pending.matching(body.recipient), actor=actor)
        pending.clear()
        return {"active": True, "recipient": keyring.recipient}

    @app.post("/api/keys/rotate")
    def rotate_key(body: RecipientBody, actor: str = Depends(operator)) -> dict[str, Any]:
        count = rotate(store, keyring, pending.matching(body.recipient), actor=actor)
        pending.clear()
        return {"rotated_records": count, "recipient": keyring.recipient}

    @app.get("/api/backup")
    def backup(request: Request) -> PlainTextResponse:
        grant = request.query_params.get("grant")
        if grant is not None:
            if not settings.grant_secret or not _grants.verify(
                settings.grant_secret, grant, method="GET", path=_grants.BACKUP_PATH, now=time.time()
            ):
                raise HTTPException(status_code=401, detail="The backup grant is missing, expired or not valid.")
            actor = "backup-grant"
        else:
            actor = operator_actor(request, settings)
        document = _archive.backup_document(store, keyring, actor=actor)
        headers = {**NO_STORE, "Content-Disposition": 'attachment; filename="secrets-store-backup.txt"'}
        return PlainTextResponse(document, headers=headers)

    @app.put("/internal/repositories/{owner}/{repo}/records/{kind}/{name}")
    def intake_ciphertext(owner: str, repo: str, kind: str, name: str, body: CiphertextBody, request: Request) -> dict[str, Any]:
        """Stores age ciphertext a sandbox encrypted to the active recipient. It is refused unless it opens with the active key."""
        bundle_caller(request, settings)
        repository = repository_id(owner, repo)
        record_kind(kind)
        try:
            ciphertext = base64.b64decode(body.ciphertext_b64, validate=True)
        except (binascii.Error, ValueError):
            raise HTTPException(status_code=400, detail="The ciphertext is not base64.") from None
        if len(ciphertext) > MAX_RECORD_BYTES * 2:
            raise HTTPException(status_code=413, detail="The ciphertext is too large.")
        with keyring.lock:
            try:
                decrypt(ciphertext, keyring.identity)
            except Exception:
                raise HTTPException(status_code=422, detail="The ciphertext does not open with the active key.") from None
            revision = store.write_ciphertext(
                repository,
                kind,
                name,
                ciphertext,
                expected_revision=body.expected_revision,
                actor=body.actor,
                action="sandbox write",
            )
        return {"revision": revision}

    @app.get("/internal/repositories/{owner}/{repo}/records")
    def record_metadata(owner: str, repo: str, request: Request) -> dict[str, Any]:
        """Kinds, names and revisions only, for the Factory Backend's compare-and-swap. No value."""
        bundle_caller(request, settings)
        repository = repository_id(owner, repo)
        return {
            "repository": repository,
            "records": [
                {"kind": meta.kind, "name": meta.name, "revision": meta.revision} for meta in store.list_records(repository)
            ],
        }

    @app.get("/internal/repositories/{owner}/{repo}/bundle")
    def launch_bundle(owner: str, repo: str, request: Request) -> dict[str, Any]:
        caller = bundle_caller(request, settings)
        repository = repository_id(owner, repo)
        return _archive.launch_bundle(store, keyring, repository, actor=caller)

    return app
