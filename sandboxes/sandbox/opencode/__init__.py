"""The OpenCode Provider: one Shared Sign-in per card, holding the Go API key that the usage endpoint verifies."""

from ._consumers import is_available, read_key, shared_key
from ._flow import FLOW, KeyRefused, KeyUnverified, OpenCodeFlow, SignInUnavailable
from ._usage import KeyRejected, SubscriptionRequired, Unavailable, fetch_usage, plausible_key

__all__ = [
    "FLOW", "KeyRefused", "KeyRejected", "KeyUnverified", "OpenCodeFlow", "SignInUnavailable",
    "SubscriptionRequired", "Unavailable", "fetch_usage", "is_available", "plausible_key", "read_key",
    "shared_key",
]
