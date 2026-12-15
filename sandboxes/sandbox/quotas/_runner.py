"""Quota policy orchestration; provider work stays outside the state authority."""

from datetime import timedelta
import logging
from time import sleep

from sandbox.providers import QUOTA_KINDS, titles, with_quota
from sandbox.sign_ins import sign_ins

from . import _antigravity, _claude, _codex, _leases, _opencode
from ._models import ProfileResult, QuotaError, Run, ping_skip_reason, utc_now

logger = logging.getLogger(__name__)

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


def _no_ping_reason(run, policy, provider, quota):
    """Why this row may not ping, or None when it may. Manual runs bypass only the no-ping period."""
    if run.source == "check":
        return "check_only"
    if not policy.ping_allowed(provider):
        return "ping_disabled"
    if run.source == "cron" and policy.no_ping.contains(utc_now()):
        return "no_ping_period"
    return ping_skip_reason(quota)


def _check_profile(store, run, provider, name, open_profile, display_name=None, sign_in_name=None):
    row = ProfileResult(provider=provider, profile=name, display_name=display_name, sign_in_name=sign_in_name)
    try:
        state = store.get_quota_state()
        previous = next((p for p in state.profiles if (p.provider, p.profile) == (provider, name)), None)
        if previous:
            row.reset_pending = previous.reset_pending
        with open_profile() as account:
            _observe(account, row)
            reason = _no_ping_reason(run, state.policy, provider, row.quota)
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


# Each Provider's module says how its check reads a leased Sign-in (its open_lease); the runner owns the lease itself.
_OPENERS = {"antigravity": _antigravity, "codex": _codex, "claude": _claude, "opencode": _opencode}


def _check_card(store, run, provider, card, lease):
    """Check one leased Sign-in, then settle the lease: save what the check rotated, or hold it, then release."""
    read_back = _leases.ReadBack()
    module = _OPENERS[provider]
    try:
        row = _check_profile(store, run, provider, card.id, lambda: module.open_lease(lease, read_back),
                             display_name=card.name, sign_in_name=lease.sign_in_name)
    finally:
        problem = _leases.settle(lease, read_back)
    if problem:
        row.action = "error"
        row.error = f"{row.error}; {problem}" if row.error else problem
    return row


def _skipped_row(store, provider, card, reason):
    """A card with no Sign-in that can be leased now. Its last observation stays visible, dated by checked_at."""
    row = ProfileResult(provider=provider, profile=card.id, display_name=card.name, action="skipped",
                        skip_reason=reason)
    previous = next((p for p in store.get_quota_state().profiles if (p.provider, p.profile) == (provider, card.id)), None)
    if previous:
        row.quota, row.checked_at = previous.quota, previous.checked_at
    return row


def _check_provider(store, run, signs, provider):
    """Check every card of one Provider: one lease per card, or a logged skip that names the card and the reason."""
    title = titles()[provider]
    provider_cards = _leases.cards(signs, provider)
    if not provider_cards:
        logger.info("Quota Refresher skipped %s: no Provider Account is added", title)
    for card in provider_cards:
        try:
            lease, reason = _leases.acquire(signs, provider, card)
        except Exception as exc:  # noqa: BLE001 - one card's failure must not stop the other cards' checks
            logger.warning("Quota Refresher could not lease a Sign-in for %s account %s (%s)",
                           title, card.name, type(exc).__name__)
            run.profiles.append(ProfileResult(provider=provider, profile=card.id, display_name=card.name,
                                              action="error", error=f"Quota operation failed ({type(exc).__name__})"))
            continue
        if lease is None:
            logger.info("Quota Refresher skipped %s account %s: no eligible Sign-in (%s)", title, card.name, reason)
            run.profiles.append(_skipped_row(store, provider, card, reason))
        else:
            run.profiles.append(_check_card(store, run, provider, card, lease))


def _status(run: Run) -> str:
    errors = sum(row.error is not None for row in run.profiles)
    if not run.profiles or errors == len(run.profiles):
        return "error"
    if errors or all(row.action == "skipped" for row in run.profiles):
        return "partial"
    return "ok"


def execute_refresh(store, run: Run):
    try:
        state = store.get_quota_state()
        if not state.active_run or state.active_run.id != run.id:
            return state
        signs = sign_ins()
        for kind in QUOTA_KINDS:
            for entry in with_quota(kind):
                _check_provider(store, run, signs, entry.id)
        run.status = _status(run)
        if not run.profiles:
            run.error = "No quota profiles are configured"
    except Exception as exc:
        run.status = "error"
        run.error = f"Quota refresher failed ({type(exc).__name__})"
    run.finished_at = utc_now()
    return store.finish_quota_run(run)
