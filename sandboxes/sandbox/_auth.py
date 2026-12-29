"""HTTP authentication for the Factory Backend."""

from __future__ import annotations

import base64
import os
import secrets

from fastapi import HTTPException, Request, status

# A sandbox credential may reach only the repository environment record API, the Agent Feedback submission endpoint, and the read-only
# Factory Test User route (ADR 0234); its actions decide what it may do there. Every other path keeps the Dashboard
# login, so a compromised project sandbox cannot manage the Factory.
_SCOPED_PATHS = ("/api/project-records", "/api/agent-feedback/submissions", "/api/factory-test-user")


def _scoped_path(path: str) -> bool:
    return any(path == prefix or path.startswith(f"{prefix}/") for prefix in _SCOPED_PATHS)


def _sandbox_scope(token: str):
    from sandbox.sandbox_credentials._store import default_sandbox_credential_store

    try:
        return default_sandbox_credential_store().verify(token)
    except Exception:  # noqa: BLE001 - an unavailable store is an authentication failure, never a pass
        return None


def sandbox_scope(request: Request):
    """The repository scope attached by a successful sandbox-credential authentication, if any."""
    return getattr(request.state, "sandbox_scope", None)


def agent_session(request: Request):
    """The active Agent Session attached to this request, if any (ADR 0232)."""
    return getattr(request.state, "agent_session", None)


def agent_session_token(request: Request) -> str | None:
    """The raw Agent Session token presented by the BFF or middleware; never logged."""
    return getattr(request.state, "agent_session_token", None)


def _agent_session_scope(token: str):
    from sandbox.agent_sessions._store import default_agent_session_store

    try:
        return default_agent_session_store().verify(token)
    except Exception:  # noqa: BLE001 - an unavailable store is an authentication failure, never a pass
        return None


def verify_host_grant(request: Request) -> bool:
    """Validate a presented host grant for this exact method and path.

    Returns True and records ``request.state.host_grant`` when a grant token was
    accepted. Returns False when no grant token was presented so the caller can
    continue with its own authentication. Raises HTTPException 401 when a
    presented grant is malformed, expired, or does not cover this route.
    """
    auth_header = request.headers.get("Authorization")
    query_grant = request.query_params.get("grant")
    grant_token = ""
    if auth_header and auth_header.startswith("Bearer "):
        grant_token = auth_header[7:].strip()
    elif query_grant:
        grant_token = query_grant.strip()
    if not grant_token.startswith("fhg1."):
        return False
    from sandbox.host_api._grants import HostGrantError, grant_secret, verify_grant

    try:
        verify_grant(grant_secret(os.environ), grant_token, request.method, request.url.path)
    except HostGrantError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
        ) from None
    request.state.host_grant = True
    return True


def check_authentication(request: Request) -> None:
    """Enforce Dashboard Basic authentication, an Agent Session, or a repository-scoped sandbox credential on its narrow paths.

    The favicon and health paths bypass authentication. Raises HTTPException
    with status 500 if credentials are not configured, or 401 for missing,
    malformed, or rejected authentication.
    """
    if request.url.path in ("/favicon.ico", "/health"):
        return

    session_header = request.headers.get("X-Agent-Session")
    if session_header is not None:
        token = session_header.strip()
        session = _agent_session_scope(token) if token else None
        if session is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired Agent Session",
                headers={"Cache-Control": "no-store"},
            )
        request.state.agent_session = session
        request.state.agent_session_token = token
        return

    if verify_host_grant(request):
        return

    auth_header = request.headers.get("Authorization")
    if auth_header and auth_header.startswith("Bearer "):
        scope = _sandbox_scope(auth_header[7:].strip())
        if scope is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid sandbox credential",
            )
        if not _scoped_path(request.url.path):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="This sandbox credential is limited to repository environment records",
            )
        request.state.sandbox_scope = scope
        return

    expected_user = os.environ.get("WEB_UI_USERNAME")
    expected_pass = os.environ.get("WEB_UI_PASSWORD")

    if not expected_user or not expected_pass:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Server authentication misconfigured: WEB_UI_USERNAME and WEB_UI_PASSWORD must be set",
        )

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
