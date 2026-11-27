"""Short, serialized quota transitions owned by the Factory State Authority."""

from datetime import timedelta
from uuid import uuid4

from ._models import ProfileResult, QuotaState, Run, utc_now

# Longer than the Modal worker timeout: never steal a claim from a live worker.
RUN_LEASE = timedelta(minutes=12)


class QuotaStateMixin:
    def get_quota_state(self) -> QuotaState:
        return self._get_record(self.root_dir / "quotas.json", QuotaState) or QuotaState()

    def set_quota_enabled(self, enabled: bool) -> QuotaState:
        with self._lock:
            state = self.get_quota_state()
            state.enabled = enabled
            self._write_model_file(self.root_dir / "quotas.json", state)
            self._commit_volume()
            return state

    def claim_quota_run(self, source: str) -> Run | None:
        with self._lock:
            state = self.get_quota_state()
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
            self._write_model_file(self.root_dir / "quotas.json", state)
            self._commit_volume()
            return run

    def finish_quota_run(self, run: Run) -> QuotaState:
        with self._lock:
            state = self.get_quota_state()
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
            self._write_model_file(self.root_dir / "quotas.json", state)
            self._commit_volume()
            return state

    def reserve_quota_ping(self, run_id: str, provider: str, profile: str) -> bool:
        """Persist intent before contacting an LLM; fence duplicates and uncertain retries."""
        with self._lock:
            state = self.get_quota_state()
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
            row.last_ping_attempt_at = utc_now()
            self._write_model_file(self.root_dir / "quotas.json", state)
            self._commit_volume()
            return True
