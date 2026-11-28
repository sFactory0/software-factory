"""Quota policy orchestration; provider work stays outside the state authority."""

from contextlib import nullcontext
from zoneinfo import ZoneInfo

from . import _antigravity, _codex
from ._models import ProfileResult, QuotaError, Run, ping_skip_reason, utc_now


def _quiet_hours():
    return utc_now().astimezone(ZoneInfo("Asia/Kolkata")).hour < 6


def _check_profile(store, run, provider, name, open_profile):
    row = ProfileResult(provider=provider, profile=name)
    try:
        with open_profile() as account:
            row.quota = account.fetch_numbers()
            row.checked_at = utc_now()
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
                row.quota = account.fetch_numbers()
                row.checked_at = utc_now()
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
            errors = sum(row.error is not None for row in run.profiles)
            run.status = "error" if errors == len(run.profiles) else "partial" if errors else "ok"
    except Exception as exc:
        run.status = "error"
        run.error = f"Quota refresher failed ({type(exc).__name__})"
    run.finished_at = utc_now()
    return store.finish_quota_run(run)
