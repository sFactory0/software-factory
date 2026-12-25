"""Credential checks for the Secrets Store API (ADR 0241).

Operator routes take the Factory Dashboard's shared Basic login (ADR 0103) and fail closed with 500 when
it is not configured. The launch-bundle route takes a bearer token that only the Factory Host holds.
"""

from __future__ import annotations

import base64
import binascii
import secrets

from fastapi import HTTPException, Request

from secrets_store_api._settings import Settings

_BASIC_HEADERS = {"WWW-Authenticate": 'Basic realm="Secrets Dashboard", charset="UTF-8"'}


def operator_actor(request: Request, settings: Settings) -> str:
    """Return the operator's username after a constant-time Basic-auth comparison."""
    if not settings.operator_username or not settings.operator_password:
        raise HTTPException(status_code=500, detail="Operator login is not configured.")
    header = request.headers.get("authorization", "")
    if not header.lower().startswith("basic "):
        raise HTTPException(status_code=401, detail="Sign in required.", headers=_BASIC_HEADERS)
    try:
        decoded = base64.b64decode(header[6:].strip(), validate=True).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError, ValueError):
        raise HTTPException(status_code=401, detail="Sign in required.", headers=_BASIC_HEADERS) from None
    username, separator, password = decoded.partition(":")
    user_ok = secrets.compare_digest(username.encode("utf-8"), settings.operator_username.encode("utf-8"))
    password_ok = secrets.compare_digest(password.encode("utf-8"), settings.operator_password.encode("utf-8"))
    if not separator or not (user_ok and password_ok):
        raise HTTPException(status_code=401, detail="Sign in required.", headers=_BASIC_HEADERS)
    return username


def bundle_caller(request: Request, settings: Settings) -> str:
    """The Factory Backend's bearer token; the bundle route is refused without one."""
    if not settings.bundle_token:
        raise HTTPException(status_code=500, detail="The launch bundle token is not configured.")
    header = request.headers.get("authorization", "")
    presented = header[7:].strip() if header.lower().startswith("bearer ") else ""
    if not presented or not secrets.compare_digest(presented.encode("utf-8"), settings.bundle_token.encode("utf-8")):
        raise HTTPException(status_code=401, detail="Bearer token required.")
    return "factory-backend"
