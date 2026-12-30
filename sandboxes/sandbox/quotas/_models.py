"""Strict quota observations, independent of terminal-oriented quota checkers."""

from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from ._policy import PROVIDER_TITLES, QuotaPolicy

HISTORY_PAGE_SIZE = 3


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class QuotaError(RuntimeError):
    """A credential-safe provider failure suitable for the dashboard."""


class QuotaNotDue(Exception):
    """A scheduled run was requested before the policy's interval elapsed."""

    def __init__(self, next_due_at: datetime | None):
        super().__init__("A scheduled quota run is not due yet")
        self.next_due_at = next_due_at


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
    monthly: Window | None = None  # Only OpenCode Go reports a monthly allowance.


class ProfileResult(BaseModel):
    provider: Literal["antigravity", "codex", "claude", "opencode"]
    profile: str  # The Provider Account card's id: the key this row's history is kept under.
    display_name: str | None = None  # The card's name.
    sign_in_name: str | None = None  # The Sign-in that was checked, for example "Sign-in 2".
    skip_reason: str | None = None  # Why no Sign-in could be leased; set when action is "skipped".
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
    summary: str

    @model_validator(mode="before")
    @classmethod
    def legacy_switch_entry(cls, data):
        """Entries written while the master Automatic Refresher switch existed carried only `enabled`."""
        if isinstance(data, dict) and "summary" not in data and "enabled" in data:
            return {"changed_at": data.get("changed_at"),
                    "summary": f"Automatic Refresher turned {'on' if data['enabled'] else 'off'}"}
        return data


class QuotaState(BaseModel):
    policy: QuotaPolicy = Field(default_factory=QuotaPolicy)
    last_scheduled_at: datetime | None = None
    active_run: Run | None = None
    last_run: Run | None = None
    profiles: list[ProfileResult] = Field(default_factory=list)
    history: list[Run] = Field(default_factory=list)
    settings_history: list[RefresherSettingChange] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def legacy_master_switch(cls, data):
        """A paused refresher (`enabled: false`, no policy) starts with every ping setting off; other legacy state is all on."""
        if isinstance(data, dict) and "policy" not in data and data.get("enabled") is False:
            return {**data, "policy": {"ping": dict.fromkeys(PROVIDER_TITLES, False)}}
        return data


class QuotaPage(QuotaState):
    next_scheduled_at: datetime | None = None
    history_page: int = 1
    history_page_size: int = HISTORY_PAGE_SIZE
    history_total: int = 0


def ping_skip_reason(quota: QuotaNumbers) -> str | None:
    """Only a full, apparently unstarted window may receive a dummy request."""
    if quota.weekly.remaining_pct < 3:
        return "weekly_below_3_percent"
    if quota.monthly is not None and quota.monthly.remaining_pct < 3:
        return "monthly_below_3_percent"
    if quota.five_hour.remaining_pct != 100:
        return "window_already_started"
    reset = quota.five_hour.reset_at
    seconds = (reset - utc_now()).total_seconds() if reset else None
    if seconds is not None and 0 < seconds <= 4 * 3600 + 58 * 60:
        return "window_already_started"
    return None
