"""Writing Model: one dashboard-managed model for T3 writing and Scratchpad Issues (ADR 0115)."""

# Import order matters: ``_settings`` has no ``sandbox.apps`` dependency, so the state store
# can import the mixin while ``sandbox.apps`` is still initializing.
from ._settings import FactorySettings, FactorySettingsMixin, effective_default_repository
from ._errors import WritingModelUnavailable
from ._apply import apply_on_launch, apply_to_running, apply_to_sandbox, resolve_launch_entry
from ._opencode import resolve_opencode_binary
from ._run import run_writing_json
from ._routes import settings_router

__all__ = [
    "FactorySettings", "FactorySettingsMixin", "WritingModelUnavailable", "apply_on_launch",
    "apply_to_running", "apply_to_sandbox", "effective_default_repository",
    "resolve_launch_entry", "resolve_opencode_binary", "run_writing_json", "settings_router",
]
