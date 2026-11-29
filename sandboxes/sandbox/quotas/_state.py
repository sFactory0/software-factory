"""Serialized quota transitions backed by FactoryStateStore SQLite."""

from datetime import timedelta
from uuid import uuid4

from ._models import ProfileResult, QuotaState, Run, utc_now

RUN_LEASE = timedelta(minutes=12)


class QuotaStateMixin:
    def get_quota_state(self) -> QuotaState:
        with self._tx(read_only=True) as conn:
            return self._db_get_singleton(conn, "quotas", QuotaState) or QuotaState()

    def set_quota_enabled(self, enabled: bool) -> QuotaState:
        with self._tx() as conn:
            state = self._db_get_singleton(conn, "quotas", QuotaState) or QuotaState()
            state.enabled = enabled
            self._db_put_singleton(conn, "quotas", state)
            return state

    def claim_quota_run(self, source: str) -> Run | None:
        with self._tx() as conn:
            state = self._db_get_singleton(conn, "quotas", QuotaState) or QuotaState()
            now = utc_now()
            if state.active_run:
                if now - state.active_run.started_at < RUN_LEASE:
                    return None
                abandoned = state.active_run.model_copy(update={
                    "status": "error", "finished_at": now,
                    "error": "Refresher worker did not complete before its lease expired",
                })
                state.history = [abandoned, *state.history][:20]
            run = Run(id=uuid4().hex, source=source, started_at=now)
            state.active_run = run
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
                    if old and row.last_ping_at is None:
                        row.last_ping_at = old.last_ping_at
                    if old and row.last_ping_attempt_at is None:
                        row.last_ping_attempt_at = old.last_ping_attempt_at
                state.profiles = run.profiles
            state.history = [run, *state.history][:20]
            self._db_put_singleton(conn, "quotas", state)
            return state

    def reserve_quota_ping(self, run_id: str, provider: str, profile: str) -> bool:
        """Persist intent before contacting an LLM; fence duplicates and uncertain retries."""
        with self._tx() as conn:
            state = self._db_get_singleton(conn, "quotas", QuotaState) or QuotaState()
            run = state.active_run
            if not run or run.id != run_id or utc_now() - run.started_at >= RUN_LEASE:
                raise ValueError("Quota execution claim is no longer valid")
            if run.source == "cron" and not state.enabled:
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
