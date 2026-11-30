"""Quota policy orchestration; provider work stays outside the state authority."""

from contextlib import nullcontext
from datetime import timedelta
from time import sleep
from zoneinfo import ZoneInfo

import os

from . import _antigravity, _claude, _codex
from ._models import ProfileResult, QuotaError, Run, ping_skip_reason, utc_now

RESET_RECHECK_DELAYS = (15, 30, 60, 120)
RECHECK_RUN_BUDGET = timedelta(minutes=9)


def _observe(account, row):
    row.quota = account.fetch_numbers()
    row.checked_at = utc_now()
    if row.quota.five_hour.reset_at is not None:
        row.reset_pending = False


def _observe_ping(store, run, account, row):
    row.reset_pending = True
    _observe(account, row)
    store.record_quota_observation(run.id, row)
    for delay in RESET_RECHECK_DELAYS:
        # Keep follow-up reads below the worker/claim budget, even with several profiles.
        if not row.reset_pending or utc_now() + timedelta(seconds=delay + 60) >= run.started_at + RECHECK_RUN_BUDGET:
            break
        sleep(delay)
        _observe(account, row)
        store.record_quota_observation(run.id, row)


def _quiet_hours():
    return utc_now().astimezone(ZoneInfo("Asia/Kolkata")).hour < 6


def _check_profile(store, run, provider, name, open_profile):
    row = ProfileResult(provider=provider, profile=name)
    try:
        previous = next((p for p in store.get_quota_state().profiles if (p.provider, p.profile) == (provider, name)), None)
        if previous:
            row.reset_pending = previous.reset_pending
        with open_profile() as account:
            _observe(account, row)
            reason = "check_only" if run.source == "check" else ping_skip_reason(row.quota)
            if run.source == "cron" and _quiet_hours():
                reason = "quiet_hours"
            if reason:
                row.action = reason
            elif not store.reserve_quota_ping(run.id, provider, name):
                row.action = "recent_ping_attempt_or_paused"
            else:
                account.ping()
                row.last_ping_at = utc_now()
                row.action = "pinged"
                _observe_ping(store, run, account, row)
    except Exception as exc:
        row.action = "error"
        row.quota = None  # Never display stale/guessed numbers as a current observation.
        row.error = str(exc) if isinstance(exc, QuotaError) else f"Quota operation failed ({type(exc).__name__})"
    return row


def execute_refresh(store, run: Run):
    try:
        state = store.get_quota_state()
        if not state.active_run or state.active_run.id != run.id:
            return state
        if run.source == "cron" and not state.enabled:
            run.status = "skipped_paused"
        elif run.source == "cron" and _quiet_hours():
            run.status = "skipped_quiet_hours"
        else:
            try:
                accounts = _antigravity.configured_profiles()
            except QuotaError as exc:
                accounts = []
                run.profiles.append(ProfileResult(provider="antigravity", profile="Configuration",
                                                   action="error", error=str(exc)))
            for name, token in accounts:
                run.profiles.append(_check_profile(store, run, "antigravity", name,
                    lambda token=token: nullcontext(_antigravity.AntigravityProfile(token))))
            run.profiles.append(_check_profile(store, run, "codex", "B", lambda: _codex.open_profile(store)))
            if os.environ.get("CLAUDE_PROFILE_VOLUME_PREFIX", "").strip():
                run.profiles.append(_check_profile(store, run, "claude", "B", lambda: _claude.open_profile(store)))
            errors = sum(row.error is not None for row in run.profiles)
            run.status = "error" if errors == len(run.profiles) else "partial" if errors else "ok"
    except Exception as exc:
        run.status = "error"
        run.error = f"Quota refresher failed ({type(exc).__name__})"
    run.finished_at = utc_now()
    return store.finish_quota_run(run)
