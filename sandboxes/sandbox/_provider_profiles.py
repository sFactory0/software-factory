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

# Reservations are stamped before the sandbox exists; a refresh must not treat them as stale in that window.
RESERVATION_GRACE = timedelta(minutes=30)


def owner_state(volume, client, owner_path, *, environment=None, provider="profile"):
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
        if owner["id"]:
            sandbox = modal.Sandbox.from_id(owner["id"], client=client)
        else:
            kwargs = {"environment_name": environment} if environment else {}
            sandbox = modal.Sandbox.from_name(owner["app"], name, include_terminated=True, client=client, **kwargs)
            if sandbox.get_tags().get(f"{provider}_attempt") != name:
                return "unknown", name
        return ("in use", name) if sandbox.poll() is None else ("available", None)
    except (KeyError, ValueError, TypeError, modal.exception.Error):
        return "unknown", name if isinstance(name, str) else None


def _reserved_recently(owner: dict) -> bool:
    stamp = owner.get("reserved_at")
    if not isinstance(stamp, str):
        return False
    return datetime.now(timezone.utc) - datetime.fromisoformat(stamp) < RESERVATION_GRACE


def release_stale_owner(volume, client, owner_path, *, environment=None, provider="profile"):
    """Clears owner_path only when its sandbox is verifiably absent or terminated.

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
        try:
            if owner["id"]:
                sandbox = modal.Sandbox.from_id(owner["id"], client=client)
            else:
                kwargs = {"environment_name": environment} if environment else {}
                sandbox = modal.Sandbox.from_name(owner["app"], name, include_terminated=True, client=client, **kwargs)
                if sandbox.get_tags().get(f"{provider}_attempt") != name:
                    return "unknown", name
        except modal.exception.NotFoundError:
            if owner.get("id") is None and _reserved_recently(owner):
                return "reserving", name
            sandbox = None
        if sandbox is not None and sandbox.poll() is None:
            return "in_use", name
        volume.remove_file(owner_path)
    except (KeyError, ValueError, TypeError, modal.exception.Error, OSError):
        return "unknown", name if isinstance(name, str) else None
    return "cleared", name


def inspect_volume(prefix, label, client, auth_file, owner_path, *, environment=None, create=False, provider="profile", owner_inspector=None):
    options = {"environment_name": environment} if environment else {}
    volume = modal.Volume.from_name(f"{prefix}-{label.lower()}", version=2, create_if_missing=create, client=client, **options)
    try:
        volume.hydrate()
        try:
            saved = any(PurePosixPath(entry.path).name == PurePosixPath(auth_file).name for entry in volume.listdir(auth_file))
        except (FileNotFoundError, modal.exception.NotFoundError):
            saved = False
        inspect_owner = owner_inspector or (lambda vol, cli, **opts: owner_state(vol, cli, owner_path, provider=provider, **opts))
        state, name = inspect_owner(volume, client, environment=environment)
    except modal.exception.NotFoundError:
        state, name, saved = "not created", None, False
    except (modal.exception.Error, OSError):
        state, name, saved = "unknown", None, False
    return volume, saved, state, name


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
    tags[f"{provider}_profile"] = profile.label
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
