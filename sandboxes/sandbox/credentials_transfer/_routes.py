"""Basic-authenticated Credentials Transfer routes.

Both routes need the dashboard login typed again (checked here, throttled) and a passphrase. Every error is fixed text;
the request body is read by hand, with a size limit, because FastAPI's own validation errors echo the submitted input,
and here the input is a password, a passphrase, or a file of credentials. Nothing is cached.
"""

import json
import logging
import threading

from fastapi import APIRouter, Depends, Request, Response
from fastapi.concurrency import run_in_threadpool

from sandbox import age_passphrase
from sandbox._route_helpers import NO_STORE as _NO_STORE
from sandbox._route_helpers import fail as _fail
from sandbox._route_helpers import no_cache as _no_cache

from ._relogin import LOGIN_GATE, LockedOut, NotConfigured, WrongPassword
from ._service import CredentialsTransfer, InvalidTransfer, NothingToTransfer

logger = logging.getLogger(__name__)

MAX_REQUEST_BYTES = 1_000_000
EXPORT_FILE_NAME = "software-factory-credentials.age"
# age's scrypt uses hundreds of megabytes per run, so one transfer at a time.
_BUSY = threading.Lock()

router = APIRouter(prefix="/api/credentials-transfer", tags=["Credentials Transfer"], dependencies=[Depends(_no_cache)])


async def _read_body(request: Request) -> dict:
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > MAX_REQUEST_BYTES:
        raise _fail(413, "The file is too large to be a Credentials Transfer.")
    chunks, total = [], 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > MAX_REQUEST_BYTES:
            raise _fail(413, "The file is too large to be a Credentials Transfer.")
        chunks.append(chunk)
    try:
        body = json.loads(b"".join(chunks))
    except ValueError:
        raise _fail(400, "The request was not understood.") from None
    if not isinstance(body, dict):
        raise _fail(400, "The request was not understood.")
    return body


def _authorize(body: dict) -> None:
    try:
        LOGIN_GATE.check(body.get("login_password"))
    except LockedOut as exc:
        raise _fail(429, "Too many wrong passwords. Try again later.", **{"Retry-After": str(exc.retry_after)}) from None
    except NotConfigured:
        raise _fail(503, "This Factory has no dashboard password configured, so credentials cannot be transferred.") from None
    except WrongPassword:
        raise _fail(403, "The dashboard password is not correct.") from None


def _run(action):
    if not _BUSY.acquire(blocking=False):
        raise _fail(429, "Another transfer is in progress. Try again in a moment.", **{"Retry-After": "5"})
    try:
        return action()
    except age_passphrase.InvalidPassphrase as exc:
        raise _fail(422, str(exc)) from None
    except age_passphrase.NotDecryptable as exc:
        raise _fail(422, str(exc)) from None
    except (NothingToTransfer, InvalidTransfer) as exc:
        raise _fail(422, str(exc) or "This Factory holds no Connection or Sign-in to transfer.") from None
    except Exception as exc:  # noqa: BLE001 - the text of an exception here could carry a credential
        logger.warning("Credentials Transfer failed: %s", type(exc).__name__)
        raise _fail(503, "Credentials Transfer is temporarily unavailable.") from None
    finally:
        _BUSY.release()


@router.post("/export")
async def export_credentials(request: Request):
    body = await _read_body(request)
    _authorize(body)
    passphrase = body.get("passphrase")
    file = await run_in_threadpool(_run, lambda: CredentialsTransfer().export_file(passphrase))
    headers = {**_NO_STORE, "Content-Disposition": f'attachment; filename="{EXPORT_FILE_NAME}"'}
    return Response(file, media_type="text/plain; charset=utf-8", headers=headers)


@router.post("/import")
async def import_credentials(request: Request):
    body = await _read_body(request)
    _authorize(body)
    file, passphrase = body.get("file"), body.get("passphrase")
    if not isinstance(file, str) or not file:
        raise _fail(400, "Choose the Credentials Transfer file to import.")
    return await run_in_threadpool(_run, lambda: CredentialsTransfer().import_file(file.encode("utf-8"), passphrase))
