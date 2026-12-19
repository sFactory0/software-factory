"""Official Release consumer onboarding: local web wizard and bootstrap orchestration."""

from ._models import BootstrapDraft, DraftPatch, OnboardingStatus, OnboardingStep
from ._orchestrator import INSTALL_STEPS, build_install_env, default_runner, redacted, run_install
from ._service import OnboardingConflict, OnboardingService
from ._web import create_onboarding_app

__all__ = [
    "BootstrapDraft",
    "DraftPatch",
    "INSTALL_STEPS",
    "OnboardingConflict",
    "OnboardingService",
    "OnboardingStatus",
    "OnboardingStep",
    "build_install_env",
    "create_onboarding_app",
    "default_runner",
    "redacted",
    "run_install",
]
