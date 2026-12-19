"""Volume I/O for one working copy: staging leased blobs, reading them back, wiping them, and the retired claim file.

Blobs are written owner-only and only when the Sign-in is complete. Nothing here touches the Factory Host store.
"""

from __future__ import annotations

import io
import json
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping

import modal

from sandbox.providers import sign_in_blob_names

from ._layout import LAUNCH_GRACE_SECONDS, LEGACY_OWNER_PATH, Layout
from ._modal import STOPPED

_MISSING = (FileNotFoundError, modal.exception.NotFoundError)
_RESERVATION = timedelta(seconds=LAUNCH_GRACE_SECONDS)


def stage(volume: Any, layout: Layout, files: Mapping[str, bytes]) -> None:
    """Write every blob of the Sign-in at the provider home, mode 0600. A partial Sign-in is refused."""
    names = sign_in_blob_names(layout.provider)
    if any(name not in files for name in names):
        raise RuntimeError(f"The {layout.title} Sign-in is incomplete and cannot be staged")
    with volume.batch_upload(force=True) as upload:
        for name in names:
            upload.put_file(io.BytesIO(bytes(files[name])), layout.path(name), mode=0o600)


def read_back(volume: Any, layout: Layout) -> dict[str, bytes]:
    """The blobs as the sandbox left them. Any missing or unreadable blob raises: the caller then holds the Sign-in."""
    return {name: b"".join(volume.read_file(layout.path(name))) for name in sign_in_blob_names(layout.provider)}


def wipe(volume: Any, layout: Layout) -> None:
    """Remove every staged blob. A blob already absent is fine; any other failure propagates."""
    for name in sign_in_blob_names(layout.provider):
        try:
            volume.remove_file(layout.path(name))
        except _MISSING:
            continue


def legacy_claim_busy(volume: Any, layout: Layout, adapter: Any, *, client: Any, environment: str | None) -> bool:
    """True while a claim file from the retired Sign-in Pool may still name a running sandbox on this slot.

    An unreadable claim counts as busy: a slot is free only when Modal confirms it.
    """
    try:
        raw = b"".join(volume.read_file(LEGACY_OWNER_PATH))
    except _MISSING:
        return False
    except Exception:  # noqa: BLE001 - any read failure keeps the slot unavailable
        return True
    try:
        owner = json.loads(raw)
        name, app = owner["name"], owner["app"]
    except (KeyError, TypeError, ValueError):
        return True
    if not isinstance(name, str) or not name:
        return True
    if not owner.get("id") and _reserved_recently(owner.get("reserved_at")):
        return True
    verdict = adapter.liveness(client=client, environment=environment, app=app, name=name,
                               sandbox_id=owner.get("id"), tag=layout.legacy_tag)
    return verdict not in STOPPED


def _reserved_recently(stamp: Any) -> bool:
    if not isinstance(stamp, str):
        return False
    try:
        return datetime.now(timezone.utc) - datetime.fromisoformat(stamp) < _RESERVATION
    except ValueError:
        return True
