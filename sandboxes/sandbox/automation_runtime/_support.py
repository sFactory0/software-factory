"""Run lease, persistence, and cleanup helpers shared by the runtime executor."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from sandbox.automations._models import now_iso
from sandbox.providers import titles

from ._state import load_meta, request_id, save_meta


class _Stopped(RuntimeError):
    def __init__(self, status: str, detail: str):
        self.status, self.detail = status, detail


class RuntimeSupportMixin:
    def _quiesce_original(self, task, run):
        original = self.docker_factory(self.factory_store.root_dir, run.resume_of)
        original.stop()
        if original.state.is_dir():
            original_run = self.store.get_run(run.resume_of)
            with self.credentials_factory(
                self.factory_store,
                task,
                run.resume_of,
                original.state,
                self._remaining(run),
                run=original_run,
                recovering=True,
            ) as credentials:
                credentials.settle()

    def _check(self, run, fence):
        current = self.store.get_run(run.id)
        if current is None:
            raise _Stopped("interrupted", "Run record disappeared")
        if current.status in {"cancel_requested", "cancelled"}:
            raise _Stopped("cancelled", "Run was cancelled")
        if self.clock() >= self._deadline(run):
            raise _Stopped("timed_out", "Automation run deadline expired")
        # A no-op fenced update is an authoritative lease check before each side effect.
        self.store.update_run(run.id, fence=fence)

    def _persist(self, run, fence, **updates):
        if "status" in updates:
            current = self.store.get_run(run.id)
            updates["logs"] = [
                *getattr(current, "logs", []),
                f"{now_iso()} Run {updates['status']}",
            ][-200:]
        self.store.update_run(run.id, fence=fence, **updates)

    def _finish(self, run, fence, status, **updates):
        for key, value in self._survival_defaults(run).items():
            updates.setdefault(key, value)
        if status == "interrupted":
            updates.setdefault("abandoned_at", now_iso())
        self._persist(run, fence, status=status, finished_at=now_iso(), **updates)
        return {"status": status, "finished_at": now_iso(), **updates}

    def _survival_defaults(self, run):
        root_dir = getattr(getattr(self, "factory_store", None), "root_dir", None)
        run_id = getattr(run, "id", "")
        if not root_dir or not run_id:
            return {}
        directory = Path(root_dir) / "automations" / "runs" / run_id
        if not directory.is_dir():
            return {}

        def nonempty(path):
            try:
                return path.is_dir() and not path.is_symlink() and any(path.iterdir())
            except OSError:
                return False

        return {
            "checkout_survived": nonempty(directory / "workspace"),
            "conversation_survived": nonempty(directory / "state" / "t3"),
        }

    def _waiting(self, run, fence, provider):
        """Keep the run queued with its reason; the worker retries it after a short delay."""
        text = f"Waiting for an eligible {titles()[provider]} Sign-in"
        current = self.store.get_run(run.id)
        if current is None or current.summary != text:
            self.log(run, fence, text)
        return {"status": "queued", "summary": text}

    def _remaining(self, run):
        return max(1, int(self._deadline(run) - self.clock()))

    @staticmethod
    def _deadline(run):
        return (
            datetime.fromisoformat(run.deadline_at).timestamp()
            if run.deadline_at
            else float("inf")
        )

    @staticmethod
    def _argv(value):
        return (
            isinstance(value, list)
            and bool(value)
            and all(isinstance(x, str) and x and "\x00" not in x for x in value)
        )

    @staticmethod
    def _branch(run):
        return f"factory/automation-{run.publication_id or run.id}"

    _request_id = staticmethod(request_id)
    _load_meta = staticmethod(load_meta)
    _save_meta = staticmethod(save_meta)
