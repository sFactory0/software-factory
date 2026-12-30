"""Sign-ins on the Factory Host: every LLM Sign-in in one store, leased to each consumer in turn or together.

Consumers call ``SignIns.lease`` (or ``acquire_for_launch``), and the Factory Host owns the saved copy.
Exclusive Sign-ins (Codex, Claude) allow one lease at a time; shared Sign-ins (Antigravity, OpenCode) allow many.
"""

from ._instances import DEFAULT_INSTANCE_ID, account_home, instance_ids, slug
from ._lease import Lease, LeaseLost, NoSignInAvailable, SelectedAccountUnavailable
from ._launch import NONE, ProviderLeases, Selection, acquire_for_launch, validate_selections
from ._routes import create_router
from ._service import SignIns, sign_ins
from ._store import CONSUMER_KINDS, SHARING

__all__ = [
    "CONSUMER_KINDS",
    "DEFAULT_INSTANCE_ID",
    "Lease",
    "LeaseLost",
    "NONE",
    "NoSignInAvailable",
    "ProviderLeases",
    "SHARING",
    "SelectedAccountUnavailable",
    "Selection",
    "SignIns",
    "account_home",
    "acquire_for_launch",
    "create_router",
    "instance_ids",
    "sign_ins",
    "slug",
    "validate_selections",
]
