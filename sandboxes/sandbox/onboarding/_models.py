"""Bootstrap draft, steps, and status for Official Release onboarding."""

from __future__ import annotations

from datetime import UTC, datetime
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

_HOST_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?$")
_USER_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_DOMAIN_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?$")


def now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


class BootstrapDraft(BaseModel):
    """Consumer Bootstrap Configuration collected before any Factory Dashboard exists."""

    model_config = ConfigDict(extra="forbid")

    release_version: str | None = None
    ssh_host: str = ""
    ssh_user: str = "root"
    ssh_port: int = 22
    ssh_key_path: str = ""
    apps_base_domain: str = ""
    dashboard_username: str = ""
    dashboard_password: str = Field(default="", repr=False)
    cloudflare_dns_api_token: str = Field(default="", repr=False)

    @field_validator("ssh_host")
    @classmethod
    def _host(cls, value: str) -> str:
        clean = (value or "").strip()
        if clean and not _HOST_RE.fullmatch(clean):
            raise ValueError("Enter a hostname or IP address for the Factory Host.")
        return clean

    @field_validator("ssh_user")
    @classmethod
    def _user(cls, value: str) -> str:
        clean = (value or "").strip()
        if clean and not _USER_RE.fullmatch(clean):
            raise ValueError("Enter a valid SSH user.")
        return clean

    @field_validator("ssh_port")
    @classmethod
    def _port(cls, value: int) -> int:
        if not (1 <= int(value) <= 65535):
            raise ValueError("SSH port must be between 1 and 65535.")
        return int(value)

    @field_validator("ssh_key_path")
    @classmethod
    def _key_path(cls, value: str) -> str:
        clean = (value or "").strip()
        if "\n" in clean or "\r" in clean or "\x00" in clean:
            raise ValueError("Enter one SSH private key path.")
        return clean

    @field_validator("apps_base_domain")
    @classmethod
    def _domain(cls, value: str) -> str:
        clean = (value or "").strip().lower().strip(".")
        if clean and not _DOMAIN_RE.fullmatch(clean):
            raise ValueError("Enter the App Base Domain, such as apps.example.com.")
        return clean

    @field_validator("dashboard_username")
    @classmethod
    def _dashboard_user(cls, value: str) -> str:
        clean = (value or "").strip()
        if "\n" in clean or "\r" in clean or "\x00" in clean:
            raise ValueError("Dashboard username must be one line.")
        return clean

    @field_validator("dashboard_password", "cloudflare_dns_api_token")
    @classmethod
    def _secret_line(cls, value: str) -> str:
        clean = value or ""
        if "\n" in clean or "\r" in clean or "\x00" in clean:
            raise ValueError("Secret values must be single lines.")
        return clean

    def public(self) -> dict[str, object]:
        return {
            "release_version": self.release_version,
            "ssh_host": self.ssh_host,
            "ssh_user": self.ssh_user,
            "ssh_port": self.ssh_port,
            "ssh_key_path": self.ssh_key_path,
            "apps_base_domain": self.apps_base_domain,
            "dashboard_username": self.dashboard_username,
            "dashboard_password_set": bool(self.dashboard_password),
            "cloudflare_dns_set": bool(self.cloudflare_dns_api_token),
        }

    def missing_fields(self) -> list[str]:
        missing = []
        for field in ("ssh_host", "ssh_user", "ssh_key_path", "apps_base_domain", "dashboard_username"):
            if not str(getattr(self, field)).strip():
                missing.append(field)
        if not self.dashboard_password:
            missing.append("dashboard_password")
        return missing

    def secret_values(self) -> tuple[str, ...]:
        return tuple(value for value in (self.dashboard_password, self.cloudflare_dns_api_token) if value)


class DraftPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    release_version: str | None = None
    ssh_host: str | None = None
    ssh_user: str | None = None
    ssh_port: int | None = None
    ssh_key_path: str | None = None
    apps_base_domain: str | None = None
    dashboard_username: str | None = None
    dashboard_password: str | None = None
    cloudflare_dns_api_token: str | None = None


class OnboardingStep(BaseModel):
    id: str
    label: str
    status: Literal["queued", "running", "succeeded", "failed", "skipped"] = "queued"
    detail: str | None = None
    started_at: str | None = None
    finished_at: str | None = None


class OnboardingStatus(BaseModel):
    state: Literal["idle", "installing", "succeeded", "failed"] = "idle"
    steps: list[OnboardingStep] = Field(default_factory=list)
    draft: dict[str, object] = Field(default_factory=dict)
    release_version: str | None = None
    commit: str | None = None
    host_url: str | None = None
    error: str | None = None
