"""Sign-ins on the Factory Host: every LLM Sign-in in one store, leased to each consumer in turn or together.

Consumers call ``SignIns.lease`` (or ``acquire_for_launch``), and the Factory Host owns the saved copy.
Exclusive Sign-ins (Codex, Claude) allow one lease at a time; shared Sign-ins (Antigravity, OpenCode) allow many.
"""

from ._lease import Lease, LeaseLost, NoSignInAvailable
from ._launch import ProviderLeases, acquire_for_launch
from ._routes import create_router
from ._service import SignIns, sign_ins
from ._store import CONSUMER_KINDS, SHARING

__all__ = [
    "CONSUMER_KINDS",
    "Lease",
    "LeaseLost",
    "NoSignInAvailable",
    "ProviderLeases",
    "SHARING",
    "SignIns",
    "acquire_for_launch",
    "create_router",
    "sign_ins",
]
