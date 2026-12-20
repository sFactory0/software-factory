"""One interface for live thread discovery, registration, and explicit fallback enrollment."""
from __future__ import annotations

from datetime import timedelta
import hashlib

from shared.model_fallback.policy import eligible, normalized, timestamp
from . import _runtime
from ._models import Policy, resolve_sequence


class Service:
    def __init__(self, coordinator):
        self.coordinator = coordinator
        self.store = coordinator.store

    def sandbox(self, sandbox_id):
        features = self.store.get_sandbox_features(sandbox_id)
        if not features or features.status != "ready" or not features.t3 or not features.t3_url:
            raise ValueError("Select a recorded running sandbox with T3 Code")
        sb = self.coordinator._get_running_sandbox(sandbox_id, features.profile)
        if sb is None:
            raise ValueError("This sandbox is no longer running")
        return sb, features

    def discover(self, sandbox_id):
        sb, _ = self.sandbox(sandbox_id)
        data = _runtime.inspect(sb)
        existing = {app.thread_id: app.app_id for app in self.store.list_apps() if app.sandbox_id == sandbox_id}
        return {
            "environment_id": data["environment_id"], "server_version": data["server_version"],
            "providers": data["providers"],
            "threads": [{**t, "app_id": existing.get(t["id"])} for t in data["threads"] if eligible(t)],
        }

    def register(self, sandbox_id, thread_id, request):
        from sandbox.apps._models import FactoryAppRecord, build_direct_chat_url
        sb, features = self.sandbox(sandbox_id)
        # Revalidate current state on registration; a stale dropdown is not authority.
        data = _runtime.inspect(sb)
        thread = next((t for t in data["threads"] if t["id"] == thread_id), None)
        if not thread or not eligible(thread):
            raise ValueError("This conversation is no longer eligible; refresh Open T3 threads")
        project = next((p for p in data["projects"] if p["id"] == thread["projectId"]), None)
        if not project or not data.get("environment_id"):
            raise ValueError("T3 did not provide the conversation's project/environment")
        selection = thread["modelSelection"]
        provider = next((p for p in data["providers"] if p["instance_id"] == selection["instanceId"]), None)
        if not provider:
            raise ValueError("The conversation's Provider is unavailable")
        policy = Policy.model_validate(self.store.get_agent_config()[0]["fallback"])
        sequence = resolve_sequence(request, policy, provider["provider"], selection["model"])
        identity = hashlib.sha256(f"{sandbox_id}:{thread_id}".encode()).hexdigest()[:20]
        app = FactoryAppRecord(
            app_id=f"app_t3_{identity}", slug=f"t3-{identity}", title=thread.get("title") or "T3 conversation",
            template="blank", web_app=False, grill_with_docs=False, imported=True,
            status="ready", workspace_ready=True, sandbox_id=sandbox_id,
            sandbox_name=features.sandbox_name, requested_sandbox_id=sandbox_id, profile=features.profile,
            testing=features.testing, vm=features.vm, memory=features.memory, modal=features.modal,
            sops=features.sops, browser=features.browser, react_native=features.react_native,
            environment_id=data["environment_id"],
            project_id=thread["projectId"], thread_id=thread_id, t3_url=features.t3_url,
            chat_url=build_direct_chat_url(features.t3_url, data["environment_id"], thread_id),
            workspace_path=thread.get("worktreePath") or project["workspaceRoot"],
            repo_base_path=project["workspaceRoot"], worktree_branch=thread.get("branch"),
            provider=provider["provider"], provider_instance_id=selection["instanceId"], model=selection["model"],
            fallback=request, fallback_sequence=sequence,
        )
        app, created = self.store.register_existing_thread(app)
        if created and sequence:
            try:
                self._start(sb, features, app, thread)
            except RuntimeError as exc:
                app = self.store.update_app(app.app_id, fallback_error=str(exc))
        return {"app": app.model_dump(), "created": created}

    @staticmethod
    def _start(sb, features, app, thread, origin=None):
        origin = origin or thread["modelSelection"]
        return _runtime.apply(sb, app.sandbox_id, {
            "thread_id": app.thread_id, "origin": origin, "current": thread["modelSelection"],
            "sequence": [choice.selection() for choice in app.fallback_sequence],
            "expires_at": (timestamp(features.created_at) or 0) + timedelta(hours=24).total_seconds(),
        })

    def apply(self, app_id, request):
        app = self.store.get_app(app_id)
        if not app or not app.sandbox_id or not app.thread_id:
            raise ValueError("Factory App has no running T3 conversation")
        sb, features = self.sandbox(app.sandbox_id)
        # Pause acknowledgement is independent of T3 availability and fences an old sequence.
        paused = _runtime.state(sb, app.sandbox_id, app.thread_id, pause=True)
        if request.mode == "off":
            self.store.update_app(app_id, fallback=request, fallback_sequence=[], fallback_error=None)
            return {"state": paused, "sequence": []}
        data = _runtime.inspect(sb)
        thread = next((t for t in data["threads"] if t["id"] == app.thread_id), None)
        if not thread or thread.get("archivedAt") or thread.get("settledOverride") == "settled":
            raise ValueError("Conversation is missing, archived, or settled")
        provider = next((p for p in data["providers"] if p["instance_id"] == thread["providerInstanceId"]), None)
        if not provider:
            raise ValueError("Conversation Provider is unavailable")
        source, source_provider = policy_source(thread, paused, data["providers"], app.provider)
        policy = Policy.model_validate(self.store.get_agent_config()[0]["fallback"])
        sequence = resolve_sequence(request, policy, source_provider, source["model"])
        app = self.store.update_app(app_id, fallback=request, fallback_sequence=sequence, fallback_error=None)
        try:
            result = self._start(sb, features, app, thread, origin=source) if sequence else paused
        except RuntimeError as exc:
            self.store.update_app(app_id, fallback_error=str(exc))
            raise
        return {"state": result, "sequence": [c.model_dump() for c in sequence]}

    def status(self, app_id):
        app = self.store.get_app(app_id)
        if not app or not app.sandbox_id or not app.thread_id:
            raise ValueError("Factory App has no T3 conversation")
        sb, _ = self.sandbox(app.sandbox_id)
        state = _runtime.state(sb, app.sandbox_id, app.thread_id)
        data = _runtime.inspect(sb)
        thread = next((t for t in data["threads"] if t["id"] == app.thread_id), None)
        source, provider = policy_source(thread, state, data["providers"], app.provider) if thread else ({"model": app.model}, app.provider)
        return {"state": state, "thread": thread, "providers": data["providers"],
                "starting_provider": provider, "starting_model": source["model"], "sequence": [c.model_dump() for c in app.fallback_sequence],
                "request": app.fallback.model_dump(), "error": app.fallback_error}


def start_for_launch(store, sb, app, features):
    """Fresh launches enroll only their saved sequence; no default edits can change it."""
    if not app.fallback_sequence:
        return None
    data = _runtime.inspect(sb)
    thread = next((t for t in data["threads"] if t["id"] == app.thread_id), None)
    if thread is None:
        raise RuntimeError("Cannot enroll: T3 conversation is missing")
    return Service._start(sb, features, app, thread)


def policy_source(thread, state, providers, default_provider):
    selection = thread["modelSelection"]
    if state and normalized(state.get("current", {})) == normalized(selection):
        selection = state.get("origin", selection)
    provider = next((p["provider"] for p in providers if p["instance_id"] == selection["instanceId"]), default_provider)
    return selection, provider
