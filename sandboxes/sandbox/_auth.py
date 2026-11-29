"""HTTP Basic authentication dependency shared between Factory Backend and Deployment Backend."""

from __future__ import annotations

import base64
import os
import secrets

from fastapi import HTTPException, Request, status


def check_authentication(request: Request) -> None:
    """Enforces HTTP Basic authentication against WEB_UI_USERNAME and WEB_UI_PASSWORD.

    The favicon and health paths bypass authentication. Raises HTTPException
    with status 500 if credentials are not configured, or 401 for missing,
    malformed, or rejected authentication.
    """
    if request.url.path in ("/favicon.ico", "/health"):
        return

    expected_user = os.environ.get("WEB_UI_USERNAME")
    expected_pass = os.environ.get("WEB_UI_PASSWORD")

    if not expected_user or not expected_pass:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Server authentication misconfigured: WEB_UI_USERNAME and WEB_UI_PASSWORD must be set",
        )

    auth_header = request.headers.get("Authorization")
    if not auth_header:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
            headers={"WWW-Authenticate": 'Basic realm="Factory Dashboard"'},
        )

    if not auth_header.startswith("Basic "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication scheme; expected Basic authentication",
            headers={"WWW-Authenticate": 'Basic realm="Factory Dashboard"'},
        )

    try:
        encoded = auth_header[6:].strip()
        decoded = base64.b64decode(encoded).decode("utf-8")
        username, password = decoded.split(":", 1) if ":" in decoded else (decoded, "")
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid Basic authentication encoding",
            headers={"WWW-Authenticate": 'Basic realm="Factory Dashboard"'},
        )

    if not (secrets.compare_digest(username, expected_user) and secrets.compare_digest(password, expected_pass)):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect authentication credentials",
            headers={"WWW-Authenticate": 'Basic realm="Factory Dashboard"'},
        )
