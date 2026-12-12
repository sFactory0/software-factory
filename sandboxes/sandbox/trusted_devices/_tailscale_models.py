"""The Factory Host's Tailscale node, its netmap peers, and the last saved scan."""

from __future__ import annotations

from pydantic import BaseModel, Field


class TailscaleHost(BaseModel):
    """The Factory Host's own Tailscale node, as last read over SSH."""

    installed: bool = False
    connected: bool = False
    id: str | None = None
    hostname: str | None = None
    dns_name: str | None = None
    os: str | None = None
    addresses: list[str] = Field(default_factory=list)
    version: str | None = None
    tailnet: str | None = None
    tags: list[str] = Field(default_factory=list)
    key_expiry: str | None = None
    auth_url: str | None = None
    backend_state: str | None = None
    error: str | None = None
    checked_at: str | None = None


class TailscalePeer(BaseModel):
    """One peer in the Factory Host's netmap; the host's own view, not the API's."""

    id: str = ""
    hostname: str = ""
    dns_name: str | None = None
    os: str | None = None
    addresses: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    user: str | None = None
    online: bool = False
    direct: bool = False
    relay: str | None = None
    last_seen: str | None = None
    expired: bool = False
    key_expiry: str | None = None


class TailscaleState(BaseModel):
    host: TailscaleHost = Field(default_factory=TailscaleHost)
    peers: list[TailscalePeer] = Field(default_factory=list)
    scanned_at: str | None = None
    revision: int = 0
