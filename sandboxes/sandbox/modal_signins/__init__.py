"""Modal Sign-ins staged directly inside the sandbox: launch claims, save-back, CLI transport, and cleanup.

No Modal working Volume is created or mounted. Exclusive Codex and Claude Sign-ins are written into
the sandbox at their account homes; controlled termination reads them back before stop; the retired
working-Volume cleanup command remains as a separate one-time operator action.
"""

from ._launch import ModalSignIns, modal_sign_ins_for_launch
from ._providers import (
    CONSUMER_KIND,
    EXCLUSIVE,
    PROVIDER_IDS,
    ProviderPlan,
    SHARED,
    acquire,
    attachment_records,
    build_plan,
    confirm_removed,
    credential_path,
    indexed,
    live_leases_for_sandbox,
    reattach,
    settle_sandbox,
    signs_for,
    stage_credentials,
    stage_signins,
    terminate_and_confirm,
)
from ._routes import create_router, unavailable_detail
from ._service import ModalSignInsService
from ._settlement import settle_modal_termination

__all__ = [
    "CONSUMER_KIND",
    "EXCLUSIVE",
    "ModalSignIns",
    "ModalSignInsService",
    "PROVIDER_IDS",
    "ProviderPlan",
    "SHARED",
    "acquire",
    "attachment_records",
    "build_plan",
    "confirm_removed",
    "create_router",
    "credential_path",
    "indexed",
    "live_leases_for_sandbox",
    "modal_sign_ins_for_launch",
    "reattach",
    "settle_modal_termination",
    "settle_sandbox",
    "signs_for",
    "stage_credentials",
    "stage_signins",
    "terminate_and_confirm",
    "unavailable_detail",
]
