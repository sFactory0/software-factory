"""Host-held OpenCode Go API key (OpenCode Sign-in): management routes, verification, and launch consumers."""

from ._consumers import is_available, signing_key
from ._routes import router
from ._service import InvalidKey, SignInService
from ._usage import KeyRejected, SubscriptionRequired, Unavailable, fetch_usage, plausible_key

__all__ = [
    "InvalidKey", "KeyRejected", "SignInService", "SubscriptionRequired", "Unavailable",
    "fetch_usage", "is_available", "plausible_key", "router", "signing_key",
]
