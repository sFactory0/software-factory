"""The run-scoped seam shared by the automation runtime peer modules."""

from __future__ import annotations

from typing import Any, Callable, Protocol

from sandbox.automations._bundle import (
    BUNDLE_NO_CHANGES,
    BundleArtifact,
    InvalidBundleError,
    collect_bundle,
    raise_bundle_failure,
)
from sandbox.automations._models import now_iso

from ._state import bundle_script


class RunSink(Protocol):
    """The run operations a peer module may use instead of executor internals."""

    store: Any
    sleep: Callable[[float], None]

    def current(self, run: Any) -> Any: ...

    def persist(self, run: Any, fence: int, **updates: Any) -> None: ...

    def finish(
        self, run: Any, fence: int, status: str, **updates: Any
    ) -> dict[str, Any]: ...

    def log(self, run: Any, fence: int, line: str) -> None: ...

    def ensure_active(self, run: Any, fence: int) -> None: ...

    def remaining(self, run: Any) -> int: ...

    def remaining_seconds(self, run: Any) -> float: ...

    def load_meta(self, container: Any) -> dict[str, Any]: ...

    def save_meta(self, container: Any, changes: dict[str, Any]) -> None: ...

    def bundle(
        self, container: Any, image: str, run: Any, fence: int, base: str
    ) -> BundleArtifact | None: ...

    def quiesce(self, container: Any, credentials: Any) -> None: ...

    def publisher(self) -> Any: ...


STOP_UNCONFIRMED = "The runtime could not be stopped; its Sign-ins stay reserved until an operator recovers them"


class RunSinkMixin:
    """Thin adapter from RuntimeExecutor's private run operations to RunSink."""

    def _quiesce(self, container, credentials):
        """Stop the runtime, then save and release its Sign-ins. An unconfirmed stop or save holds them instead."""
        if credentials is not None and credentials.quiesced:
            return
        try:
            container.stop()
        except Exception:
            if credentials is not None:
                credentials.hold_all(STOP_UNCONFIRMED)
            raise
        if credentials is not None:
            credentials.settle()

    def current(self, run):
        return self.store.get_run(run.id) or run

    def persist(self, run, fence, **updates):
        return self._persist(run, fence, **updates)

    def finish(self, run, fence, status, **updates):
        return self._finish(run, fence, status, **updates)

    def log(self, run, fence, line):
        current = self.store.get_run(run.id)
        safe = getattr(self.store, "_sanitize_log", lambda text: text)(line)
        self._persist(
            run,
            fence,
            logs=[*getattr(current, "logs", []), f"{now_iso()} {safe}"][-200:],
        )

    def ensure_active(self, run, fence):
        return self._check(run, fence)

    def remaining(self, run):
        return self._remaining(run)

    def remaining_seconds(self, run):
        return max(0.0, self._deadline(run) - self.clock())

    def load_meta(self, container):
        return self._load_meta(container)

    def save_meta(self, container, changes):
        return self._save_meta(container, changes)

    def _bundle(self, container, image, run, fence, base):
        result = container.stage(
            image,
            ["/bin/sh", "-c", bundle_script(base)],
            timeout=min(120, self._remaining(run)),
            output=True,
            check_cancel=lambda: self._check(run, fence),
        )
        if result.returncode == BUNDLE_NO_CHANGES:
            return None
        if result.returncode:
            raise_bundle_failure(result.returncode)
        root_dir = getattr(getattr(self, "factory_store", None), "root_dir", None)
        if root_dir is None:
            raise InvalidBundleError("Automation bundle host artifact directory is unavailable")
        return collect_bundle(container, root_dir, run, base)

    def bundle(self, container, image, run, fence, base):
        return self._bundle(container, image, run, fence, base)

    def quiesce(self, container, credentials):
        return self._quiesce(container, credentials)

    def publisher(self):
        return self.github_factory(self.factory_store, self.store)
