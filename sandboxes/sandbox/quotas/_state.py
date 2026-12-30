"""Serialized quota transitions backed by FactoryStateStore SQLite."""

from datetime import timedelta
from uuid import uuid4

from ._models import ProfileResult, QuotaNotDue, QuotaState, RefresherSettingChange, Run, utc_now
from ._policy import QuotaPolicy, describe_policy_change

RUN_LEASE = timedelta(minutes=12)
HISTORY_RETENTION = timedelta(hours=48)


def _prune_history(state):
    cutoff = utc_now() - HISTORY_RETENTION
    state.history = [run for run in state.history if run.started_at >= cutoff]
    return state


def _merge_profile(row, old):
    if old:
        if row.last_ping_at is None:
            row.last_ping_at = old.last_ping_at
        if row.last_ping_attempt_at is None:
            row.last_ping_attempt_at = old.last_ping_attempt_at
        if row.quota is None or row.quota.five_hour.reset_at is None:
            row.reset_pending = row.reset_pending or old.reset_pending
    return row


class QuotaStateMixin:
    def get_quota_state(self) -> QuotaState:
        with self._tx(read_only=True) as conn:
            return _prune_history(self._db_get_singleton(conn, "quotas", QuotaState) or QuotaState())

    def set_quota_policy(self, policy: QuotaPolicy, *, change_summary: str | None = None) -> QuotaState:
        """Save the policy; ``change_summary`` replaces the generated change-log text (a Settings Import uses it)."""
        with self._tx() as conn:
            state = _prune_history(self._db_get_singleton(conn, "quotas", QuotaState) or QuotaState())
            summary = change_summary or describe_policy_change(state.policy, policy)
            if summary:
                change = RefresherSettingChange(changed_at=utc_now(), summary=summary)
                state.settings_history = [change, *state.settings_history][:10]
            state.policy = policy
            self._db_put_singleton(conn, "quotas", state)
            return state

    def claim_quota_run(self, source: str, *, only_if_due: bool = False) -> Run | None:
        """Claim execution; `only_if_due` raises QuotaNotDue for a cron tick that arrives before its interval."""
        with self._tx() as conn:
            state = _prune_history(self._db_get_singleton(conn, "quotas", QuotaState) or QuotaState())
            now = utc_now()
            if source == "cron" and only_if_due and not state.policy.scheduled_run_due(state.last_scheduled_at, now):
                raise QuotaNotDue(state.policy.next_scheduled_at(state.last_scheduled_at))
            if state.active_run:
                if now - state.active_run.started_at < RUN_LEASE:
                    return None
                abandoned = state.active_run.model_copy(update={
                    "status": "error", "finished_at": now,
                    "error": "Refresher worker did not complete before its lease expired",
                })
                state.history = [abandoned, *state.history]
                _prune_history(state)
            run = Run(id=uuid4().hex, source=source, started_at=now)
            state.active_run = run
            if source == "cron":
                state.last_scheduled_at = now
            self._db_put_singleton(conn, "quotas", state, updated_at=now.isoformat())
            return run

    def finish_quota_run(self, run: Run) -> QuotaState:
        with self._tx() as conn:
            state = self._db_get_singleton(conn, "quotas", QuotaState) or QuotaState()
            if not state.active_run or state.active_run.id != run.id:
                raise ValueError("Quota run no longer owns the execution claim")
            state.active_run = None
            state.last_run = run
            if run.profiles:
                previous = {(p.provider, p.profile): p for p in state.profiles}
                for row in run.profiles:
                    old = previous.get((row.provider, row.profile))
                    _merge_profile(row, old)
                state.profiles = run.profiles
            state.history = [run, *state.history]
            _prune_history(state)
            self._db_put_singleton(conn, "quotas", state)
            return state

    def record_quota_observation(self, run_id: str, row: ProfileResult) -> None:
        """Publish progress under the run lease without changing ping reservations."""
        with self._tx() as conn:
            state = self._db_get_singleton(conn, "quotas", QuotaState) or QuotaState()
            run = state.active_run
            if not run or run.id != run_id or utc_now() - run.started_at >= RUN_LEASE:
                raise ValueError("Quota execution claim is no longer valid")
            key = (row.provider, row.profile)
            old = next((p for p in state.profiles if (p.provider, p.profile) == key), None)
            row = _merge_profile(row, old)
            state.profiles = [p for p in state.profiles if (p.provider, p.profile) != key] + [row]
            run.profiles = [p for p in run.profiles if (p.provider, p.profile) != key] + [row]
            self._db_put_singleton(conn, "quotas", _prune_history(state))

    def reserve_quota_ping(self, run_id: str, provider: str, profile: str) -> bool:
        """Persist intent before contacting an LLM; fence duplicates and uncertain retries."""
        with self._tx() as conn:
            state = self._db_get_singleton(conn, "quotas", QuotaState) or QuotaState()
            run = state.active_run
            if not run or run.id != run_id or utc_now() - run.started_at >= RUN_LEASE:
                raise ValueError("Quota execution claim is no longer valid")
            if not state.policy.ping_allowed(provider):
                return False
            if run.source == "cron" and state.policy.no_ping.contains(utc_now()):
                return False
            row = next((p for p in state.profiles if (p.provider, p.profile) == (provider, profile)), None)
            if row and row.last_ping_attempt_at and utc_now() - row.last_ping_attempt_at < timedelta(hours=5):
                return False
            if row is None:
                row = ProfileResult(provider=provider, profile=profile)
                state.profiles.append(row)
            now = utc_now()
            row.last_ping_attempt_at = now
            self._db_put_singleton(conn, "quotas", state, updated_at=now.isoformat())
            return True
