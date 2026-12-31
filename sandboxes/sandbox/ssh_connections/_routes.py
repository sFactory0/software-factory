"""FastAPI routes for per-sandbox password-based SSH Connections."""

from __future__ import annotations

from fastapi import APIRouter, Query, Response

from ._service import (
    DeleteSshConnectionResponse,
    SshConnectionEntry,
    SshConnectionsResponse,
    create_ssh_connection,
    delete_ssh_connection,
    list_ssh_connections,
)

ssh_connections_router = APIRouter(tags=["ssh-connections"])


@ssh_connections_router.get("/api/sandboxes/{sandbox_id}/ssh-connections", response_model=SshConnectionsResponse)
def api_list_ssh_connections(
    sandbox_id: str,
    response: Response,
    profile: str | None = Query(None, description="Owning Modal profile name"),
) -> SshConnectionsResponse:
    """Lists active SSH Connections and their re-copyable credentials for a running Modal sandbox."""
    result = list_ssh_connections(sandbox_id, profile=profile)
    response.headers["Cache-Control"] = "no-store"
    return result


@ssh_connections_router.post("/api/sandboxes/{sandbox_id}/ssh-connections", response_model=SshConnectionEntry)
def api_create_ssh_connection(
    sandbox_id: str,
    response: Response,
    profile: str | None = Query(None, description="Owning Modal profile name"),
) -> SshConnectionEntry:
    """Generates one UID-0 alias user and password inside a running Modal sandbox."""
    result = create_ssh_connection(sandbox_id, profile=profile)
    response.headers["Cache-Control"] = "no-store"
    return result


@ssh_connections_router.delete(
    "/api/sandboxes/{sandbox_id}/ssh-connections", response_model=DeleteSshConnectionResponse,
)
def api_delete_ssh_connection(
    sandbox_id: str,
    username: str = Query(..., description="SSH Connection username (sf-<8 hex>) to delete"),
    profile: str | None = Query(None, description="Owning Modal profile name"),
) -> DeleteSshConnectionResponse:
    """Deletes one SSH Connection, dropping only its active sshd sessions."""
    return delete_ssh_connection(sandbox_id, username, profile=profile)
