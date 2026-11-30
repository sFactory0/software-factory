"""Strict quota observations, independent of terminal-oriented quota checkers."""

from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field, field_validator


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class QuotaError(RuntimeError):
    """A credential-safe provider failure suitable for the dashboard."""


class Window(BaseModel):
    remaining_pct: float = Field(ge=0, le=100, allow_inf_nan=False)
    reset_at: datetime | None = None

    @field_validator("remaining_pct", mode="before")
    @classmethod
    def numeric_percentage(cls, value):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("Quota percentage must be a number")
        return value

    @field_validator("reset_at")
    @classmethod
    def aware_reset(cls, value):
        if value is not None and value.tzinfo is None:
            raise ValueError("Quota reset timestamp must include a timezone")
        return value


class QuotaNumbers(BaseModel):
    five_hour: Window
    weekly: Window


class ProfileResult(BaseModel):
    provider: Literal["antigravity", "codex", "claude"]
    profile: str
    checked_at: datetime | None = None
    quota: QuotaNumbers | None = None
    last_ping_at: datetime | None = None
    last_ping_attempt_at: datetime | None = None
    reset_pending: bool = False
    action: str = "not_checked"
    error: str | None = None


class Run(BaseModel):
    id: str
    source: Literal["cron", "manual", "check"]
    started_at: datetime
    finished_at: datetime | None = None
    status: str = "running"
    profiles: list[ProfileResult] = Field(default_factory=list)
    error: str | None = None


class RefresherSettingChange(BaseModel):
    changed_at: datetime
    enabled: bool


class QuotaState(BaseModel):
    enabled: bool = True
    active_run: Run | None = None
    last_run: Run | None = None
    profiles: list[ProfileResult] = Field(default_factory=list)
    history: list[Run] = Field(default_factory=list)
    settings_history: list[RefresherSettingChange] = Field(default_factory=list)


class QuotaPage(QuotaState):
    history_page: int = 1
    history_page_size: int = 20
    history_total: int = 0


def ping_skip_reason(quota: QuotaNumbers) -> str | None:
    """Only a full, apparently unstarted window may receive a dummy request."""
    if quota.weekly.remaining_pct < 3:
        return "weekly_below_3_percent"
    if quota.five_hour.remaining_pct != 100:
        return "window_already_started"
    reset = quota.five_hour.reset_at
    seconds = (reset - utc_now()).total_seconds() if reset else None
    if seconds is not None and 0 < seconds <= 4 * 3600 + 58 * 60:
        return "window_already_started"
    return None
