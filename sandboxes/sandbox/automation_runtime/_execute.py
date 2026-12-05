"""Durable host-side executor for one Automation Run."""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from sandbox.automations._github import AutomationGitHub
from sandbox.automations._store import AutomationConflict
from sandbox.automations._models import now_iso
from ._credentials import OrchestrationSpecUnavailable, RuntimeCredentials
from ._attempt_support import log, quota_identity, record_attempt, skip_attempt
from ._docker import DockerError, RunContainer
from ._images import ImageChecker
from ._outcome import ACTIVE, RuntimeProtocolError, inspect_attempt
from ._dispatch import dispatch, ensure_project, prepare_branch, wait_t3_ready
from ._orchestration import capture_and_persist, handle_terminal
from ._interaction import dispatch_pending_answer, pause_run, pending_questions
from ._state import (
    build_prompt,
    bundle_script,
    copy_resume,
    final_response,
    get_attr_or_key,
    load_meta,
    request_id,
    save_meta,
    stage_task_inputs,
    verification_tail,
)


class _Stopped(RuntimeError):
    def __init__(self, status: str, detail: str):
        self.status, self.detail = status, detail


class _AwaitingInput(RuntimeError):
    def __init__(self, questions):
        self.questions = questions


class RuntimeExecutor:
    """Run task-scoped T3 work and publish only independently verified changes.

    Factories and clock functions are injectable to keep orchestration tests offline.
    """

    def __init__(self, factory_store, automation_store, *, docker_factory=RunContainer,
                 github_factory=AutomationGitHub, credentials_factory=RuntimeCredentials,
                 checker_factory=ImageChecker, clock=time.time, sleep=time.sleep,
                 poll_seconds=1):
        self.factory_store, self.store = factory_store, automation_store
        self.docker_factory, self.github_factory = docker_factory, github_factory
        self.credentials_factory, self.checker_factory = credentials_factory, checker_factory
        self.clock, self.sleep, self.poll_seconds = clock, sleep, poll_seconds

    def check(self, task):
        return self.checker_factory(self.factory_store.root_dir).check(task)

    def execute(self, task, run, *, fence):
        return self._run(task, run, fence=fence, recovering=False)

    def recover(self, task, run, *, fence):
        return self._run(task, run, fence=fence, recovering=True)

    def _run(self, task, run, *, fence, recovering):
        container = self.docker_factory(self.factory_store.root_dir, run.id)
        container.prepare()
        github = self.github_factory(self.factory_store, self.store)
        github.deadline = self._deadline(run)
        credential_context = None
        try:
            self._check(run, fence)
            if not task.readiness.ready or not task.image_digest:
                return self._finish(run, fence, "failed", error="Task revision has no verified runtime image")
            # A resumed uncertain publication is resolved under its original receipt and identity.
            if run.resume_of or recovering:
                reconciled = self._reconcile_original(run, fence)
                if reconciled is not None:
                    return reconciled
            guard = github.open_pr_guard(task, issue=run.issue) if run.issue else github.open_pr_guard(task)
            if guard:
                status = "needs_verification" if guard == "needs_verification" else "skipped"
                return self._finish(run, fence, status, pr_url=None if status == "needs_verification" else guard,
                                    summary="An automation pull request is already open" if status == "skipped" else None,
                                    error="Existing pull request state needs verification" if status == "needs_verification" else None)
            self._check(run, fence)

            existing = container.inspect()
            if not recovering:
                preflight = self.checker_factory(self.factory_store.root_dir).preflight(task, task.image_digest)
                if not preflight["readiness"]["ready"]:
                    return self._finish(run, fence, "failed", error="Pre-run tool checks failed")
            if recovering and not existing:
                return self._finish(run, fence, "interrupted", error="Runtime container was lost; workspace is preserved")
            if recovering and not existing.get("State", {}).get("Running"):
                meta = self._load_meta(container)
                base = meta.get("base_commit") or run.base_commit
                final = meta.get("final")
                if (run.status in {"checking", "publishing"} or isinstance(final, dict) and final) and base and isinstance(final, dict) and final:
                    return self._verify_and_publish(task, run, fence, container, github, base, final)
                return self._finish(run, fence, "interrupted", error="Runtime container stopped; workspace is preserved")
            if recovering:
                meta = self._load_meta(container)
                base = meta.get("base_commit") or run.base_commit
                project = meta.get("project_id")
                if not base:
                    return self._finish(run, fence, "interrupted", error="Saved runtime identity is incomplete")
            else:
                if run.resume_of:
                    self._quiesce_original(task, run)
                copy_resume(self.factory_store.root_dir, run, container)
            if not recovering and not run.resume_of:
                base = github.prepare_checkout(task, container.workspace, task.branch)
                self._check(run, fence)
            elif not recovering:
                base = self._load_meta(container).get("base_commit") or run.base_commit
                if not base:
                    return self._finish(run, fence, "interrupted", error="Saved workspace has no base commit")
            eligible = ([run.issue.model_dump()] if run.issue else
                        github.eligible_issues(task) if task.issue_labels and not recovering else None)
            stage_task_inputs(task, container, eligible_issues=eligible)
            meta = self._load_meta(container)
            meta.update(base_commit=base, branch=self._branch(run))
            self._save_meta(container, meta)
            self._persist(run, fence, status="preparing", container_id=existing.get("Id") if existing else container.name,
                          workspace_path=str(container.workspace), branch=meta["branch"], base_commit=base)
            credential_context = self.credentials_factory(
                self.factory_store, task, run.id, container.state,
                self._remaining(run),
            )
            credentials = credential_context.__enter__()
            self._save_meta(container, {"unavailable": credentials.unavailable})
            if credentials.unavailable and len(credentials.unavailable) == len(task.models):
                return self._finish(run, fence, "failed", error="No configured Provider Sign-in is ready")
            if existing:
                wait_t3_ready(container, lambda: self._check(run, fence), lambda: self._remaining(run), self.sleep)
                project = self._load_meta(container).get("project_id")
                if not project:
                    project = ensure_project(container)
                    self._save_meta(container, {"project_id": project})
            else:
                container_id = container.start(task.image_digest)
                self._persist(run, fence, container_id=container_id)
                wait_t3_ready(container, lambda: self._check(run, fence), lambda: self._remaining(run), self.sleep)
                if not recovering:
                    prepare_branch(container, self._branch(run), base if not run.resume_of else "HEAD")
                project = ensure_project(container)
                self._save_meta(container, {**meta, "project_id": project})
            return self._attempts(task, run, fence, container, credentials, project, github, base, recovering)
        except AutomationConflict:
            self._quiesce(container, credential_context)
            credential_context = None
            return {}
        except OrchestrationSpecUnavailable:
            self._quiesce(container, credential_context)
            credential_context = None
            return self._finish(run, fence, "needs_decision",
                                summary="Needs decision: the Factory Backend cannot supply the effective Orchestration Spec")
        except _Stopped as stop:
            self._quiesce(container, credential_context)
            credential_context = None
            return self._finish(run, fence, stop.status, error=stop.detail)
        except _AwaitingInput as pause:
            updates = pause_run(self, container, run, fence, credential_context, pause.questions)
            credential_context = None
            return updates
        except (DockerError, RuntimeProtocolError, ValueError, OSError) as exc:
            self._quiesce(container, credential_context)
            credential_context = None
            return self._finish(run, fence, "failed", error=f"Automation runtime failed: {type(exc).__name__}: {exc}")
        except RuntimeError:
            self._quiesce(container, credential_context)
            credential_context = None
            return self._finish(run, fence, "needs_verification", error="A trusted external operation has an uncertain result")
        finally:
            if credential_context is not None:
                try:
                    self._quiesce(container, credential_context)
                except Exception:
                    pass
                try:
                    credential_context.__exit__(None, None, None)
                except Exception:
                    pass

    def _attempts(self, task, run, fence, container, credentials, project, github, base, recovering):
        meta = self._load_meta(container)
        if getattr(run, "continue_pending", False):
            recovering = dispatch_pending_answer(container, run, meta)
        attempts = list(meta.get("attempts", []))
        history_count = meta.get("history_count", len(attempts)) if recovering else len(attempts)
        thread_id = meta.get("thread_id")
        if recovering:
            if meta.get("pending_message") and isinstance(meta.get("pending_index"), int):
                start_at = meta["pending_index"]
            else:
                start_at = meta.get("active_index", meta.get("attempt_start", 0))
        else:
            start_at = 0
        self._save_meta(container, {"attempt_start": start_at, "history_count": history_count})
        exhausted_quotas = set(getattr(credentials, "exhausted_quotas", ())) | {
            quota_identity(credentials, row) for row in attempts[history_count:] if row.get("quota_exhausted")
        }
        if recovering and thread_id:
            # Reconnect to the saved thread and its current attempt; never dispatch twice.
            projection = container.projection(thread_id)
            runs = projection.get("runs", [])
            known = {row.get("run_id") for row in attempts}
            pending = next((item for item in reversed(runs) if item.get("id") not in known), None)
            saved_active = self._load_meta(container).get("active_run_id")
            if pending:
                t3_run = pending.get("id")
                selection = task.models[start_at] if 0 <= start_at < len(task.models) else None
                chosen = credentials.selection(selection) if selection is not None else None
                result, t3_run = self._wait(container, thread_id, t3_run, run, fence, chosen) if pending.get("status") in ACTIVE else (projection, t3_run)
                outcome = inspect_attempt(result, t3_run)
                if outcome.needs_input and pending_questions(result):
                    raise _AwaitingInput(pending_questions(result))
                self._record_attempt(run, fence, container, attempts, start_at, outcome, t3_run)
                attempts = self._load_meta(container).get("attempts") or attempts
                if selection is not None and attempts and not attempts[-1].get("provider"):
                    attempts[-1].update(provider=selection.provider, model=selection.model, sign_in_id=selection.sign_in_id)
                    self._save_meta(container, {"attempts": attempts})
                    self._persist(run, fence, attempts=attempts)
                self._save_meta(container, {"pending_message": None, "active_run_id": None, "attempt_start": start_at + 1})
                if outcome.needs_input:
                    questions = pending_questions(result)
                    if questions:
                        raise _AwaitingInput(questions)
                    return self._finish(run, fence, "needs_decision", summary="Provider requested input; no autonomous decision was made")
                if outcome.status == "completed":
                    return self._complete(task, run, fence, container, credentials, github, base, result, t3_run)
                if not outcome.quota_exhausted:
                    status = "cancelled" if outcome.status == "cancelled" else "interrupted" if outcome.status == "interrupted" else "failed"
                    return self._finish(run, fence, status, error="Recovered T3 attempt did not complete successfully")
                if selection is not None:
                    exhausted_quotas.add(quota_identity(credentials, selection))
                start_at = start_at + 1
            elif saved_active:
                recorded = next((row for row in reversed(attempts) if row.get("run_id") == saved_active), None)
                if recorded and recorded.get("quota_exhausted"):
                    start_at = recorded["index"]
                elif recorded and recorded.get("status") == "completed":
                    return self._complete(task, run, fence, container, credentials, github, base, projection, saved_active)
                else:
                    return self._finish(run, fence, "interrupted", error="Saved T3 attempt cannot be reconciled")
            elif attempts and not meta.get("pending_message"):
                recorded = attempts[-1]
                if recorded.get("status") == "completed":
                    return self._complete(task, run, fence, container, credentials, github, base,
                                          projection, recorded["run_id"])
                if recorded.get("quota_exhausted"):
                    start_at = recorded["index"]
                else:
                    return self._finish(run, fence, "failed", error="Recovered attempt failed without a quota fallback")
        for index in range(start_at, len(task.models)):
            self._check(run, fence)
            selection = task.models[index]
            if any(row.get("provider") == selection.provider and row.get("sign_in_id") == selection.sign_in_id
                   for row in credentials.unavailable):
                if index == 0:
                    return self._finish(run, fence, "failed", error="Primary Provider Sign-in is unavailable; no quota fallback was authorized")
                skip_attempt(self, run, fence, container, attempts, index, selection, "sign_in_unavailable", False)
                continue
            quota_id = quota_identity(credentials, selection)
            if quota_id in exhausted_quotas:
                skip_attempt(self, run, fence, container, attempts, index, selection, "shared_quota_exhausted", True)
                continue
            if index > 0 and attempts[history_count:]:
                log(self, run, fence, f"Switching fallback to {selection.provider}/{selection.model}")
            chosen = credentials.selection(selection)
            thread_id, t3_run = dispatch(container, run, index, project, self._branch(run),
                                          chosen, build_prompt(task, attempts), self._save_meta)
            if not t3_run:
                raise RuntimeProtocolError("T3 dispatch did not return an attempt identifier")
            self._save_meta(container, {"thread_id": thread_id, "active_run_id": t3_run,
                                        "attempts": attempts, "base_commit": base, "project_id": project})
            self._persist(run, fence, status="running", thread_id=thread_id)
            projection, t3_run = self._wait(container, thread_id, t3_run, run, fence, chosen)
            outcome = inspect_attempt(projection, t3_run)
            if outcome.needs_input and pending_questions(projection):
                raise _AwaitingInput(pending_questions(projection))
            self._record_attempt(run, fence, container, attempts, index, outcome, t3_run, selection)
            attempts = self._load_meta(container)["attempts"]
            self._save_meta(container, {"active_run_id": None, "attempts": attempts,
                                        "thread_id": thread_id, "base_commit": base, "project_id": project})
            if outcome.needs_input:
                questions = pending_questions(projection)
                if questions:
                    raise _AwaitingInput(questions)
                return self._finish(run, fence, "needs_decision", summary="Provider requested input; no autonomous decision was made")
            if outcome.quota_exhausted:
                exhausted_quotas.add(quota_id)
                continue
            if outcome.status == "cancelled" or outcome.status == "interrupted":
                return self._finish(run, fence, "cancelled" if outcome.status == "cancelled" else "interrupted",
                                    error="T3 execution stopped")
            if outcome.status != "completed":
                return self._finish(run, fence, "failed", error="T3 attempt failed; fallback is allowed only for confirmed quota exhaustion")
            return self._complete(task, run, fence, container, credentials, github, base, projection, t3_run)
        current_attempts = attempts[history_count:]
        if current_attempts and all(row.get("quota_exhausted") for row in current_attempts):
            self._quiesce(container, credentials)
            return self._finish(run, fence, "quota_blocked", error="Every available Provider selection exhausted its quota")
        self._quiesce(container, credentials)
        return self._finish(run, fence, "failed", error="No configured Provider Sign-in is ready")

    def _complete(self, task, run, fence, container, credentials, github, base, projection, t3_run):
        final = final_response(projection, t3_run)
        decision = final.get("decision")
        summary = str(final.get("summary", ""))[:1000]
        if decision == "no_change":
            self._quiesce(container, credentials)
            return self._finish(run, fence, "no_change", summary=summary or "No change required")
        if decision == "needs_decision":
            self._quiesce(container, credentials)
            return self._finish(run, fence, "needs_decision", summary=summary or "Operator decision required")
        if decision != "implement":
            self._quiesce(container, credentials)
            return self._finish(run, fence, "failed", error="T3 response did not contain a valid final decision")
        commands = final.get("verification_commands")
        if not isinstance(commands, list) or not commands or any(not self._argv(argv) for argv in commands):
            self._quiesce(container, credentials)
            return self._finish(run, fence, "failed", error="Implementation requires valid verification commands")
        if hasattr(container, "directory"):
            self._save_meta(container, {"final": final})
        self._quiesce(container, credentials)
        return self._verify_and_publish(task, run, fence, container, github, base, final)

    def _verify_and_publish(self, task, run, fence, container, github, base, final):
        summary = str(final.get("summary", ""))[:1000]
        commands = final.get("verification_commands") or []
        self._persist(run, fence, status="checking")
        verification = []
        for argv in commands:
            self._check(run, fence)
            result = container.stage(task.image_digest, argv, timeout=self._remaining(run),
                                     check_cancel=lambda: self._check(run, fence))
            verification.append({"command": argv, "exit_code": result.returncode})
            log(self, run, fence, f"Verification {' '.join(argv)} exited {result.returncode}")
            if result.returncode:
                tail = verification_tail(result)
                if tail:
                    log(self, run, fence, f"Verification output tail: {tail}")
                return self._finish(run, fence, "failed", summary=summary,
                                    error="Independent verification failed; no pull request was created")
        bundle = self._bundle(container, task.image_digest, run, fence, base)
        if not bundle:
            return self._finish(run, fence, "no_change", summary=summary or "Verification passed with no changes")
        self._persist(run, fence, status="publishing")
        self._check(run, fence)
        receipt = github.prepare_publication(run, bundle, base, summary or f"Automation: {task.name}",
                                             json.dumps(verification, separators=(",", ":")),
                                             guard=lambda: self._check(run, fence))
        state = receipt.get("state")
        if state == "published":
            return self._finish(run, fence, "completed", summary=summary, pr_url=receipt.get("pr_url"))
        if state == "open_pr":
            return self._finish(run, fence, "skipped", summary="An automation pull request is already open", pr_url=receipt.get("pr_url"))
        if state == "previously_closed":
            return self._finish(run, fence, "needs_decision", summary="A prior proposal for this change was closed")
        if state == "needs_decision":
            return self._finish(run, fence, "needs_decision", summary=receipt.get("detail") or "Selected issue needs operator review")
        if state == "needs_verification":
            return self._finish(run, fence, "needs_verification", error="Publication response is uncertain; reconcile before retrying")
        return self._finish(run, fence, "failed", error="Publication did not produce a verified result")

    def _wait(self, container, thread_id, t3_run, run, fence, selection=None):
        next_capture = 0.0
        continuations = 0
        while True:
            try:
                self._check(run, fence)
            except _Stopped as stop:
                if stop.status == "cancelled":
                    try:
                        container.control(rpc="orchestration.dispatchCommand", payload={
                            "type": "run.interrupt", "commandId": request_id(run.id, 0, "interrupt"),
                            "threadId": thread_id, "runId": t3_run})
                    except Exception:
                        pass
                raise
            projection = container.projection(thread_id)
            if time.monotonic() >= next_capture:
                capture_and_persist(self, container, run, thread_id, projection, fence)
                next_capture = time.monotonic() + 5
            outcome = inspect_attempt(projection, t3_run)
            if outcome.terminal or outcome.needs_input:
                capture_and_persist(self, container, run, thread_id, projection, fence)
                projection, t3_run, again = handle_terminal(
                    self, container, run, thread_id, t3_run, projection, outcome, fence, selection, continuations,
                )
                if again:
                    continuations += 1
                    capture_and_persist(self, container, run, thread_id, projection, fence)
                    continue
                return projection, t3_run
            self.sleep(min(self.poll_seconds, max(0.05, self._remaining(run))))

    def _reconcile_original(self, run, fence):
        target_id = run.resume_of or run.id
        original = self.store.get_run(target_id)
        receipt = self.store.get_receipt(target_id)
        if not receipt:
            return None
        state = receipt.get("state")
        if state == "published":
            return self._finish(run, fence, "completed", pr_url=receipt.get("pr_url"),
                                summary="Reconciled the original run's published pull request")
        if state in {"push_intent", "pr_intent", "needs_verification"}:
            # The trusted publisher's stable run marker is the reconciliation authority.
            result = self.github_factory(self.factory_store, self.store)
            if original is None:
                return self._finish(run, fence, "needs_verification", error="Original publication receipt cannot be reconciled")
            guard = result.reconcile_publication(original)
            if guard:
                return self._finish(run, fence, "completed", pr_url=guard,
                                    summary="Reconciled the original run's pull request")
            if state == "push_intent":
                return None
            return self._finish(run, fence, "needs_verification", error="Original publication remains uncertain; no new publication was attempted")
        return None

    def _record_attempt(self, run, fence, container, attempts, index, outcome, t3_run, selection=None):
        record_attempt(self, run, fence, container, attempts, index, outcome, t3_run, selection)

    def _quiesce_original(self, task, run):
        original = self.docker_factory(self.factory_store.root_dir, run.resume_of)
        original.stop()
        if original.state.is_dir():
            with self.credentials_factory(self.factory_store, task, run.resume_of,
                                          original.state, self._remaining(run)) as credentials:
                credentials.save()

    def _bundle(self, container, image, run, fence, base):
        result = container.stage(image, ["/bin/sh", "-c", bundle_script(base)],
                                 timeout=min(120, self._remaining(run)), output=True,
                                 check_cancel=lambda: self._check(run, fence))
        path = container.output / "result.bundle"
        if result.returncode == 3:
            return None
        if result.returncode or path.is_symlink() or not path.is_file():
            raise DockerError("Could not create a safe publication bundle")
        return path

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
            updates["logs"] = [*getattr(current, "logs", []), f"{now_iso()} Run {updates['status']}"][-200:]
        self.store.update_run(run.id, fence=fence, **updates)

    def _finish(self, run, fence, status, **updates):
        self._persist(run, fence, status=status, finished_at=now_iso(), **updates)
        return {"status": status, "finished_at": now_iso(), **updates}

    def _quiesce(self, container, credentials):
        try:
            container.stop()
        except Exception:
            if credentials is not None and hasattr(credentials, "retain_reservations"):
                credentials.retain_reservations()
            raise
        if credentials is not None:
            credentials.save()

    def _remaining(self, run):
        return max(1, int(self._deadline(run) - self.clock()))

    @staticmethod
    def _deadline(run):
        return datetime.fromisoformat(run.deadline_at).timestamp() if run.deadline_at else float("inf")

    @staticmethod
    def _argv(value):
        return isinstance(value, list) and bool(value) and all(isinstance(x, str) and x and "\x00" not in x for x in value)

    @staticmethod
    def _branch(run):
        return f"factory/automation-{run.id}"

    _request_id = staticmethod(request_id)
    _load_meta = staticmethod(load_meta)
    _save_meta = staticmethod(save_meta)
