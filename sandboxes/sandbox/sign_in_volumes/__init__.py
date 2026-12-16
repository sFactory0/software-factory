"""Modal working copies of Sign-ins: slot Volumes, staging, collection, the Modal import and the CLI transport.

A launch leases its Sign-ins from the Factory Host store, stages the leased blobs onto a free slot Volume, mounts the
slot at the provider home, and collects the saved copy back once the sandbox has stopped.
"""

from ._launch import LaunchCopies, working_copies_for_launch
from ._routes import create_router, unavailable_detail
from ._service import WorkingCopies, default_service, held_for_profile, in_use_under, reconcile_on_read

__all__ = [
    "LaunchCopies", "WorkingCopies", "create_router", "default_service", "held_for_profile", "in_use_under",
    "reconcile_on_read", "unavailable_detail", "working_copies_for_launch",
]
