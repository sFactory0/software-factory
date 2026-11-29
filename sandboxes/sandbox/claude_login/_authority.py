"""Serialized Claude profile claims, attempt lifecycle, and fenced publication."""

from __future__ import annotations

from datetime import timedelta
import hashlib
import io
import os
from uuid import uuid4

from sandbox.claude_profiles import (
    AUTH_FILE,
    CONFIG_FILE,
    LABELS,
    REFRESHER_LABEL,
    SANDBOX_LABELS,
    list_profiles,
    pool_prefix,
    release_owner,
)
from sandbox.profiles import get_active_profile_name, get_client_for_profile, load_profiles_config

from ._models import Attempt, AttemptIndex, PoolView, ProfileView, Record, Scope, now
from ._oauth import start_pkce

PENDING = {"starting", "pending"}


def build_pool_view(
    modal_profile: str | None,
    environment: str,
    testing: bool,
    prefix: str,
    profiles: list,
    records: dict[str, Record],
) -> dict:
    """Assembles a PoolView payload from discovered Modal profiles and state records."""
    rows = []
    for profile in profiles:
        row = records.get(profile.label) or Record()
        owner, state = profile.sandbox_name, profile.state
        if row.lease:
            is_login = row.lease.startswith("login:")
            owner = "Claude login" if is_login else "Quota Refresher"
            state = "login" if is_login else "quota refresher"
        rows.append(
            ProfileView(
                **{
                    **profile.status(),
                    "state": state,
                    "owner": owner,
                    "account": row.account if profile.saved_login else None,
                    "last_login_at": row.last_login_at,
                    "attempt": row.attempt,
                }
            )
        )
    return PoolView(
        modal_profile=modal_profile,
        environment=environment,
        testing=testing,
        volume_prefix=prefix,
        profiles=rows,
    ).model_dump(mode="json")


def resolve_scope(scope: Scope):
    configured = load_profiles_config()
    profile = scope.profile or get_active_profile_name()
    if profile == "all" or (profile and profile not in configured):
        raise ValueError("Choose one configured Modal Profile")
    environment = configured.get(profile, {}).get("environment") or os.environ.get("MODAL_ENVIRONMENT", "main")
    client = get_client_for_profile(profile) if profile else None
    prefix = pool_prefix(os.environ.get("CLAUDE_PROFILE_VOLUME_PREFIX", ""), scope.testing)
    if not prefix:
        raise ValueError("CLAUDE_PROFILE_VOLUME_PREFIX is not configured")
    return profile, environment, client, prefix


def _save_record(store, key: str, row: Record) -> None:
    with store._tx() as conn:
        store._db_put_profile_record(conn, key, row, "claude")


def _expire_record(store, key: str, row: Record, current) -> None:
    if row.lease and row.lease_until and current >= row.lease_until:
        row.lease = row.lease_until = None
        if row.attempt and row.attempt.status in (PENDING | {"saving"}):
            row.attempt.status = "expired"
            row.attempt.finished_at = current
            row.attempt.authorization_url = None
        row.pkce_state = row.pkce_verifier = None
        _save_record(store, key, row)


def _publication_digest(creds: bytes, config: bytes | None = None) -> str:
    hasher = hashlib.sha256(creds)
    if config is not None:
        hasher.update(config)
    return hasher.hexdigest()


def _reconcile_publication(store, profile, key: str, row: Record) -> None:
    if not row.publication_digest:
        return
    try:
        creds = b"".join(profile.volume.read_file(AUTH_FILE))
        if row.publication_kind == "login":
            cfg = b"".join(profile.volume.read_file(CONFIG_FILE))
            digest = _publication_digest(creds, cfg)
        else:
            digest = _publication_digest(creds)
    except Exception:
        digest = None
    if digest == row.publication_digest:
        if row.publication_kind == "login":
            row.account = row.publication_account
            row.last_login_at = now()
            if row.attempt:
                row.attempt.status = "succeeded"
                row.attempt.error = None
                row.attempt.finished_at = now()
                row.attempt.authorization_url = None
        row.lease = row.lease_until = None
        row.publication_kind = row.publication_digest = row.publication_account = None
        row.pkce_verifier = row.pkce_state = None
        _save_record(store, key, row)


def _upload_claude_files(volume, creds: bytes, config: bytes | None = None) -> None:
    if not isinstance(creds, bytes) or len(creds) > 100_000:
        raise ValueError("Invalid Claude credential file")
    with volume.batch_upload(force=True) as upload:
        upload.put_file(io.BytesIO(creds), AUTH_FILE, mode=0o600)
        if config is not None:
            if not isinstance(config, bytes) or len(config) > 100_000:
                raise ValueError("Invalid Claude configuration file")
            upload.put_file(io.BytesIO(config), CONFIG_FILE, mode=0o600)


class ClaudeStateMixin:
    def claude_profile_status_records(self, scope: dict, *, volume_ids: dict[str, str]) -> dict:
        """Reads Claude state records without Modal network calls; flags when reconciliation is needed."""
        with self._tx(read_only=True) as conn:
            Scope.model_validate(scope)
            current = now()
            records: dict[str, dict] = {}
            needs_reconcile = False
            for label, oid in volume_ids.items():
                key = hashlib.sha256(oid.encode()).hexdigest()
                row = self._db_get_profile_record(conn, key, "claude") or Record()
                if (row.lease and row.lease_until and current >= row.lease_until) or row.publication_digest:
                    needs_reconcile = True
                records[label] = row.model_dump(mode="json")
            return {"needs_reconcile": needs_reconcile, "records": records}

    def claude_profile_operation(self, action: str, scope: dict, **params):
        """Runs inside the sole state authority, including fenced volume writes."""
        with self._lock:
            target = Scope.model_validate(scope)
            if action in {"get_pkce", "fail", "cancel"}:
                attempt_id = self._validate_id(params.get("attempt_id", ""))
                with self._tx(read_only=True) as conn:
                    idx = self._db_get_profile_attempt(conn, attempt_id, "claude")
                effective = Scope(profile=target.profile or get_active_profile_name(), testing=target.testing)
                if not idx or idx.scope != effective.model_dump() or (
                    params.get("label") and idx.label != params["label"]
                ):
                    raise ValueError("Claude login attempt is no longer current")
                key = self._validate_id(idx.record_key)
                with self._tx(read_only=True) as conn:
                    row = self._db_get_profile_record(conn, key, "claude")
                if not row or not row.attempt or row.attempt.id != attempt_id:
                    raise ValueError("Claude login attempt is no longer current")
                _expire_record(self, key, row, now())
                if action == "cancel":
                    if row.attempt.status in PENDING:
                        row.attempt.status = "cancelled"
                        row.attempt.finished_at = now()
                        row.attempt.authorization_url = None
                        row.pkce_state = row.pkce_verifier = row.lease = row.lease_until = None
                        _save_record(self, key, row)
                    return row.attempt.model_dump(mode="json")
                if action == "get_pkce":
                    if row.attempt.status not in PENDING or row.lease != f"login:{attempt_id}":
                        raise ValueError("Claude login attempt is no longer current")
                    return {"verifier": row.pkce_verifier, "state": row.pkce_state, "key": key, "label": idx.label}
                if row.attempt.status not in (PENDING | {"saving"}):
                    raise ValueError("Claude login attempt is no longer current")
                row.attempt.status = "failed"
                row.attempt.error = "Claude sign-in could not complete. Retry the login."
                row.attempt.finished_at = now()
                row.attempt.authorization_url = None
                row.pkce_verifier = row.pkce_state = row.lease = row.lease_until = None
                _save_record(self, key, row)
                return row.attempt.model_dump(mode="json")

            profile_name, environment, client, prefix = resolve_scope(target)
            if action == "reserve_sandbox" and params.get("expected_prefix", prefix) != prefix:
                raise ValueError("Claude profile prefix differs from Factory Backend configuration")
            profiles = list_profiles(prefix, client, create=True, environment=environment)
            items = {}
            for profile in profiles:
                key = hashlib.sha256(profile.volume.object_id.encode()).hexdigest()
                with self._tx(read_only=True) as conn:
                    row = self._db_get_profile_record(conn, key, "claude") or Record()
                _expire_record(self, key, row, now())
                _reconcile_publication(self, profile, key, row)
                items[profile.label] = (profile, key, row)

            def is_free(profile, row: Record) -> bool:
                return profile.state == "available" and row.lease is None and not row.publication_digest

            if action == "status":
                return build_pool_view(
                    profile_name, environment, target.testing, prefix, profiles,
                    {lbl: item[2] for lbl, item in items.items()},
                )
            if action == "reserve_sandbox":
                choices = [item for lbl, item in items.items() if lbl in SANDBOX_LABELS and is_free(item[0], item[2])]
                choices.sort(key=lambda item: not item[0].saved_login)
                if not choices:
                    return None
                profile, _, _ = choices[0]
                profile.record(params["name"], params["app"], None)
                return {"label": profile.label, "prefix": prefix, "environment": environment, "volume_id": profile.volume.object_id}

            label = params.get("label")
            if label not in LABELS:
                raise ValueError("Choose Claude Profile A, B, or C")
            profile, key, row = items[label]

            if action == "refresh_owner":
                if label not in SANDBOX_LABELS:
                    raise ValueError("Only Claude Profiles A and C host sandboxes")
                if row.lease or row.publication_digest:
                    raise ValueError(f"Claude {label} has a login or quota refresh in progress")
                result, owner = release_owner(profile.volume, client, environment=environment)
                return {"label": label, "result": result, "owner": owner}

            if action == "start":
                if row.attempt and row.attempt.status in PENDING:
                    return {"attempt": row.attempt.model_dump(mode="json"), "dispatch": False}
                if not is_free(profile, row):
                    owner = profile.sandbox_name or (
                        "Claude login" if row.lease and row.lease.startswith("login:")
                        else "Quota Refresher" if row.lease else profile.state
                    )
                    raise ValueError(f"Claude {label} is unavailable: {owner}")
                url, verifier, state = start_pkce()
                current = now()
                row.attempt = Attempt(
                    id=uuid4().hex, started_at=current,
                    expires_at=current + timedelta(minutes=15), authorization_url=url,
                )
                row.pkce_verifier, row.pkce_state = verifier, state
                row.lease, row.lease_until = f"login:{row.attempt.id}", row.attempt.expires_at
                idx = AttemptIndex(
                    record_key=key,
                    scope=Scope(profile=profile_name, testing=target.testing).model_dump(),
                    label=label,
                )
                with self._tx() as conn:
                    self._db_put_profile_attempt(conn, row.attempt.id, idx, "claude")
                    self._db_put_profile_record(conn, key, row, "claude")
                return {"attempt": row.attempt.model_dump(mode="json"), "dispatch": False}

            if action == "claim_complete":
                attempt_id = params.get("attempt_id")
                if (
                    not row.attempt
                    or row.attempt.id != attempt_id
                    or row.attempt.status not in PENDING
                    or row.lease != f"login:{attempt_id}"
                ):
                    raise ValueError("Claude login attempt is no longer current")
                row.attempt.status = "saving"
                _save_record(self, key, row)
                return {"verifier": row.pkce_verifier, "state": row.pkce_state, "key": key, "label": label}

            if action == "publish":
                attempt_id = params.get("attempt_id")
                if (
                    not row.attempt
                    or row.attempt.id != attempt_id
                    or row.attempt.status != "saving"
                    or row.lease != f"login:{attempt_id}"
                ):
                    raise ValueError("Claude login attempt is no longer current")
                if profile.state != "available":
                    raise ValueError("Claude profile ownership changed during login")
                creds, config = params["credentials"], params["config"]
                row.publication_kind = "login"
                row.publication_digest = _publication_digest(creds, config)
                row.publication_account = params.get("account")
                row.lease_until = None
                row.attempt.authorization_url = None
                _save_record(self, key, row)
                try:
                    _upload_claude_files(profile.volume, creds, config)
                except Exception:
                    row.attempt.status = "unknown"
                    row.attempt.error = "Credential save could not be confirmed; this profile remains reserved."
                    row.attempt.finished_at = now()
                    row.pkce_verifier = row.pkce_state = None
                    _save_record(self, key, row)
                    return row.attempt.model_dump(mode="json")
                row.account, row.last_login_at = row.publication_account, now()
                row.publication_kind = row.publication_digest = row.publication_account = None
                row.pkce_verifier = row.pkce_state = row.lease = row.lease_until = None
                row.attempt.status, row.attempt.error, row.attempt.finished_at = "succeeded", None, now()
                _save_record(self, key, row)
                return row.attempt.model_dump(mode="json")

            if action == "quota_claim":
                if label != REFRESHER_LABEL or not is_free(profile, row):
                    raise ValueError("Claude B is unavailable: active or unknown owner, or login in progress")
                token = f"quota:{uuid4().hex}"
                row.lease, row.lease_until = token, now() + timedelta(minutes=12)
                _save_record(self, key, row)
                return {
                    "token": token,
                    "profile": profile_name,
                    "environment": environment,
                    "prefix": prefix,
                    "volume_id": profile.volume.object_id,
                }

            if action in {"quota_publish", "quota_release"}:
                if row.lease != params.get("token") or not (row.lease or "").startswith("quota:"):
                    raise ValueError("Quota profile reservation is no longer valid")
                if action == "quota_publish":
                    if profile.state != "available":
                        raise ValueError("Claude B ownership changed; credentials were not written back")
                    deadline = row.lease_until
                    creds = params["credentials"]
                    row.publication_kind = "quota"
                    row.publication_digest = _publication_digest(creds)
                    row.lease_until = None
                    _save_record(self, key, row)
                    try:
                        _upload_claude_files(profile.volume, creds)
                    except Exception:
                        raise ValueError("Refreshed credential save is uncertain; Claude B remains reserved") from None
                    row.publication_kind = row.publication_digest = None
                    row.lease_until = deadline
                    _save_record(self, key, row)
                else:
                    if row.publication_digest:
                        return False
                    row.lease = row.lease_until = None
                    _save_record(self, key, row)
                return True

            raise ValueError("Unsupported Claude profile operation")
