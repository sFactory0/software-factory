"""Shared Modal volume and profile-token primitives for provider pools."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import PurePosixPath
from urllib.parse import urlsplit

import modal

# Reservations are stamped before the sandbox exists. A refresh must not treat one as stale inside this window,
# but a launch that dies before creating its sandbox is rolled back at once, so only a crash leaves one behind.
RESERVATION_GRACE = timedelta(minutes=5)


def _reserved_recently(owner: dict, grace: timedelta = RESERVATION_GRACE) -> bool:
    stamp = owner.get("reserved_at")
    if not isinstance(stamp, str):
        return False
    # A zero grace disables protection even when clock skew puts the stamp in the future.
    return grace > timedelta(0) and datetime.now(timezone.utc) - datetime.fromisoformat(stamp) < grace


def _owner_sandbox(owner: dict, name: str, client, environment, provider):
    """Resolves the sandbox an owner record names, or None when a name lookup finds a different attempt."""
    if owner["id"]:
        try:
            return modal.Sandbox.from_id(owner["id"], client=client)
        except modal.exception.InvalidError:
            # A malformed recorded ID cannot identify a sandbox. Verify the saved name instead;
            # lookup/auth failures still propagate and keep the claim unavailable.
            pass
    kwargs = {"environment_name": environment} if environment else {}
    sandbox = modal.Sandbox.from_name(owner["app"], name, include_terminated=True, client=client, **kwargs)
    return sandbox if sandbox.get_tags().get(f"{provider}_attempt") == name else None


def owner_state(volume, client, owner_path, *, environment=None, provider="profile"):
    """Returns (state, owner_name). Besides available, in use and unknown, a claim whose sandbox is missing is
    reserving (a launch may still be creating it) or stale (nothing is left to wait for)."""
    try:
        raw = b"".join(volume.read_file(owner_path))
    except FileNotFoundError:
        return "available", None
    name = None
    try:
        owner = json.loads(raw)
        name = owner["name"]
        if not isinstance(name, str) or not name:
            return "unknown", None
        try:
            sandbox = _owner_sandbox(owner, name, client, environment, provider)
        except modal.exception.NotFoundError:
            return ("reserving" if not owner["id"] and _reserved_recently(owner) else "stale"), name
        if sandbox is None:
            return "unknown", name
        return ("in use", name) if sandbox.poll() is None else ("available", None)
    except (KeyError, ValueError, TypeError, modal.exception.Error):
        return "unknown", name if isinstance(name, str) else None


def reservation_clearable_at(volume, owner_path):
    """When a still-reserving claim stops being protected from a refresh, or None if it cannot be read."""
    try:
        owner = json.loads(b"".join(volume.read_file(owner_path)))
        return datetime.fromisoformat(owner["reserved_at"]) + RESERVATION_GRACE
    except (KeyError, ValueError, TypeError, OSError, modal.exception.Error):
        return None


def release_stale_owner(volume, client, owner_path, *, environment=None, provider="profile",
                        grace=RESERVATION_GRACE, only=None):
    """Clears owner_path only when its sandbox is verifiably absent or terminated.

    A reservation younger than grace is kept, and with only set so is any claim held by another name.
    Returns (result, owner_name) where result is free, in_use, reserving, cleared, or unknown.
    """
    try:
        raw = b"".join(volume.read_file(owner_path))
    except FileNotFoundError:
        return "free", None
    except (modal.exception.Error, OSError):
        return "unknown", None
    name = None
    try:
        owner = json.loads(raw)
        name = owner["name"]
        if not isinstance(name, str) or not name:
            return "unknown", None
        if only is not None and name != only:
            return "unknown", name
        try:
            sandbox = _owner_sandbox(owner, name, client, environment, provider)
            if sandbox is None:
                return "unknown", name
        except modal.exception.NotFoundError:
            if not owner.get("id") and _reserved_recently(owner, grace):
                return "reserving", name
            sandbox = None
        if sandbox is not None and sandbox.poll() is None:
            return "in_use", name
        volume.remove_file(owner_path)
    except (KeyError, ValueError, TypeError, modal.exception.Error, OSError):
        return "unknown", name if isinstance(name, str) else None
    return "cleared", name


def record_owners(profiles, name, app, sandbox_id, log):
    """Stamps the created sandbox onto each reserved profile; a failed stamp stays reconcilable by name."""
    for label, profile in profiles:
        if profile:
            try:
                profile.record(name, app, sandbox_id)
            except (modal.exception.Error, OSError):
                log(f"Could not save {label} owner ID. The pending reservation can be reconciled by name.")


def release_failed_launch(profiles, name, log):
    """Best-effort rollback of reservations whose sandbox was never created; never raises."""
    for label, profile in profiles:
        if not profile:
            continue
        try:
            result, _ = profile.release(name)
        except Exception:
            result = "unknown"
        if result == "cleared":
            log(f"Released {label} profile {profile.label}: the sandbox was never created.")
        elif result != "free":
            log(f"Kept the {label} profile {profile.label} claim ({result}). Use Refresh claim in the dashboard if it stays stuck.")


def inspect_volume(prefix, label, client, auth_file, owner_path, *, environment=None, create=False, provider="profile", owner_inspector=None):
    options = {"environment_name": environment} if environment else {}
    clearable_at = None
    volume = modal.Volume.from_name(f"{prefix}-{label.lower()}", version=2, create_if_missing=create, client=client, **options)
    try:
        volume.hydrate()
        try:
            saved = any(PurePosixPath(entry.path).name == PurePosixPath(auth_file).name for entry in volume.listdir(auth_file))
        except (FileNotFoundError, modal.exception.NotFoundError):
            saved = False
        inspect_owner = owner_inspector or (lambda vol, cli, **opts: owner_state(vol, cli, owner_path, provider=provider, **opts))
        state, name = inspect_owner(volume, client, environment=environment)
        if state == "reserving":
            clearable_at = reservation_clearable_at(volume, owner_path)
    except modal.exception.NotFoundError:
        state, name, saved = "not created", None, False
    except (modal.exception.Error, OSError):
        state, name, saved = "unknown", None, False
    return volume, saved, state, name, clearable_at


def record_owner(volume, path, name, app, sandbox_id=None):
    import io
    record = {"name": name, "app": app, "id": sandbox_id}
    if sandbox_id is None:
        record["reserved_at"] = datetime.now(timezone.utc).isoformat()
    with volume.batch_upload(force=True) as upload:
        upload.put_file(io.BytesIO(json.dumps(record).encode()), path, mode=0o600)


def attach_profile(profile, provider, home, env, volumes, tags, *, mount_subpath, reserved=False, sandbox_labels=("A", "C"), home_key=None):
    if profile.label not in sandbox_labels:
        raise ValueError(f"{provider.title()} profile {profile.label} is reserved for the Quota Refresher")
    if not reserved:
        profile.record(tags["instance_name"], tags["app_name"], None)
    env.update({f"{provider.upper()}_PROFILE": profile.label, home_key or f"{provider.upper()}_HOME": home})
    volumes[home] = profile.volume.with_mount_options(sub_path=mount_subpath)
    tags[f"{provider}_attempt"] = tags["instance_name"]


def status_token(endpoint, path, secret, profile, testing, ttl, provider):
    if not secret or urlsplit(endpoint).scheme != "https" or not urlsplit(endpoint).netloc:
        return {}
    payload = base64.urlsafe_b64encode(json.dumps([profile, testing, int(time.time()) + ttl]).encode())
    sig = hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()
    return {f"{provider.upper()}_STATUS_URL": endpoint.rstrip("/") + path,
            f"{provider.upper()}_STATUS_TOKEN": f"{payload.decode()}.{sig}"}


def decode_status_token(token, secret, provider):
    try:
        payload, signature = token.split(".", 1)
        expected = hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()
        if not secret or not hmac.compare_digest(signature.encode(), expected.encode()):
            raise ValueError
        profile, testing, expires = json.loads(base64.urlsafe_b64decode(payload))
        if expires < time.time():
            raise ValueError
        return profile, testing
    except Exception:
        raise ValueError(f"Invalid or expired {provider} status token") from None


def pool_prefix(prefix, testing):
    return f"test-{prefix}" if prefix and testing else prefix
