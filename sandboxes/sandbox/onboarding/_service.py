"""Onboarding state, draft validation, release listing, and one install attempt at a time."""

from __future__ import annotations

import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Callable

from pydantic import ValidationError

from sandbox.release_channel import OfficialReleaseChannel

from ._models import BootstrapDraft, DraftPatch, OnboardingStatus, OnboardingStep, now_iso
from ._orchestrator import INSTALL_STEPS, default_runner, redacted, run_install

_SUSPICIOUS_KEYS = ("github", "gh_token", "gh_org", "github_app")


class OnboardingConflict(RuntimeError):
    """An install is already running."""


def _step_status(status: OnboardingStatus, step_id: str) -> OnboardingStep | None:
    return next((step for step in status.steps if step.id == step_id), None)


def _validation_message(exc: ValidationError) -> str:
    parts = []
    for error in exc.errors()[:4]:
        location = ".".join(str(item) for item in error.get("loc", ())) or "field"
        parts.append(f"{location}: {error.get('msg', 'invalid value')}")
    return "; ".join(parts) or "Invalid onboarding value."


class OnboardingService:
    def __init__(
        self,
        *,
        channel: OfficialReleaseChannel | None = None,
        channel_factory: Callable[[], OfficialReleaseChannel] | None = None,
        runner: Callable[..., None] = default_runner,
        start_thread: Callable[[Callable[[], None]], None] | None = None,
    ) -> None:
        self._channel = channel
        self._channel_factory = channel_factory
        self._runner = runner
        self._start_thread = start_thread or self._default_thread
        self._lock = threading.RLock()
        self._draft: dict[str, Any] = {}
        self._status = OnboardingStatus(steps=[OnboardingStep(id=step_id, label=label) for step_id, label in INSTALL_STEPS])
        self._secrets: tuple[str, ...] = ()
        self._sync_status_draft()

    @staticmethod
    def _default_thread(fn: Callable[[], None]) -> None:
        threading.Thread(target=fn, daemon=True, name="factory-onboarding-install").start()

    def channel(self) -> OfficialReleaseChannel:
        if self._channel is not None:
            return self._channel
        if self._channel_factory is not None:
            self._channel = self._channel_factory()
            return self._channel
        self._channel = OfficialReleaseChannel()
        return self._channel

    def _sync_status_draft(self) -> None:
        try:
            draft = BootstrapDraft.model_validate(self._draft)
            self._status.draft = draft.public()
        except Exception:  # noqa: BLE001 - an incomplete draft is still shown without secrets
            self._status.draft = {
                key: value for key, value in self._draft.items()
                if key not in {"dashboard_password", "cloudflare_dns_api_token"}
            }

    def list_releases(self, *, limit: int = 20) -> list[dict[str, Any]]:
        result = []
        for item in self.channel().list_releases(limit=limit):
            result.append(item.model_dump() if hasattr(item, "model_dump") else dict(item))
        return result

    def status(self) -> dict[str, Any]:
        with self._lock:
            self._sync_status_draft()
            return self._status.model_dump()

    def update_draft(self, patch: dict[str, Any]) -> dict[str, Any]:
        for key in patch:
            if key in DraftPatch.model_fields:
                continue
            if any(marker in str(key).lower() for marker in _SUSPICIOUS_KEYS):
                raise ValueError(
                    "GitHub tokens, organizations, and App installations are not part of Official Release onboarding."
                )
        try:
            parsed = DraftPatch.model_validate(patch)
        except ValidationError as exc:
            raise ValueError(_validation_message(exc)) from None
        updates = parsed.model_dump(exclude_unset=True)
        with self._lock:
            if self._status.state == "installing":
                raise OnboardingConflict("An Official Release installation is already running.")
            for key, value in updates.items():
                if value is None:
                    if key in {"release_version", "cloudflare_dns_api_token"}:
                        self._draft[key] = None if key == "release_version" else ""
                    continue
                self._draft[key] = value
            # Validate fields that are present so partial edits still fail clearly.
            try:
                candidate = BootstrapDraft.model_validate(self._draft)
            except ValidationError as exc:
                self._draft.pop(next(iter(updates), ""), None)
                raise ValueError(_validation_message(exc)) from None
            self._draft = candidate.model_dump()
            self._secrets = candidate.secret_values()
            self._status.draft = candidate.public()
            return self._status.model_dump()

    def _validated_draft(self) -> BootstrapDraft:
        try:
            draft = BootstrapDraft.model_validate(self._draft)
        except ValidationError as exc:
            raise ValueError(_validation_message(exc)) from None
        missing = draft.missing_fields()
        if missing:
            labels = ", ".join(missing)
            raise ValueError(f"Complete the onboarding form before installing: {labels}.")
        key_path = Path(draft.ssh_key_path).expanduser()
        if not key_path.is_file():
            raise ValueError(f"SSH private key file not found: {key_path}")
        return draft

    def start_install(self) -> dict[str, Any]:
        with self._lock:
            if self._status.state == "installing":
                raise OnboardingConflict("An Official Release installation is already running.")
            draft = self._validated_draft()
            self._status = OnboardingStatus(
                state="installing",
                steps=[OnboardingStep(id=step_id, label=label) for step_id, label in INSTALL_STEPS],
                draft=draft.public(),
                release_version=draft.release_version,
            )
            self._secrets = draft.secret_values()
            # Validate the release version shape and begin in the background.
            self._start_thread(lambda: self._run(draft))
            return self._status.model_dump()

    def reset(self) -> dict[str, Any]:
        with self._lock:
            if self._status.state == "installing":
                raise OnboardingConflict("Wait for the running Official Release installation before resetting.")
            self._draft = {}
            self._secrets = ()
            self._status = OnboardingStatus(
                steps=[OnboardingStep(id=step_id, label=label) for step_id, label in INSTALL_STEPS]
            )
            return self._status.model_dump()

    def _run(self, draft: BootstrapDraft) -> None:
        def on_step(step_id: str, status: str, detail: str | None = None) -> None:
            with self._lock:
                step = _step_status(self._status, step_id)
                if step is None:
                    return
                if status == "running":
                    step.status = "running"
                    step.started_at = now_iso()
                    step.detail = None
                elif status == "succeeded":
                    step.status = "succeeded"
                    step.finished_at = now_iso()
                    step.detail = detail
                elif status == "failed":
                    step.status = "failed"
                    step.finished_at = now_iso()
                    step.detail = detail
                self._status.steps = list(self._status.steps)

        try:
            verified, host_url = run_install(
                draft, channel=self.channel(), runner=self._runner, on_step=on_step
            )
            manifest = verified.manifest
            with self._lock:
                self._status.state = "succeeded"
                self._status.release_version = manifest.version
                self._status.commit = manifest.commit
                self._status.host_url = host_url
                self._status.error = None
        except Exception as exc:  # noqa: BLE001 - durable status records redacted failure
            message = redacted(str(exc), self._secrets) or "Official Release installation failed."
            with self._lock:
                running = next((step for step in self._status.steps if step.status == "running"), None)
                if running is not None:
                    running.status = "failed"
                    running.finished_at = now_iso()
                    running.detail = running.detail or message
                for step in self._status.steps:
                    if step.status == "queued":
                        step.status = "skipped"
                        step.detail = "Not run after an earlier step failed."
                self._status.state = "failed"
                self._status.error = message
