"""Serialized profile claims and credential publication for every factory entrypoint."""

from datetime import timedelta
import hashlib
import os
from uuid import uuid4

from sandbox.codex_profiles import AUTH_FILE, LABELS, SANDBOX_LABELS, list_profiles, pool_prefix, release_owner
from sandbox.profiles import get_active_profile_name, get_client_for_profile, load_profiles_config
from ._models import Attempt, AttemptIndex, PoolView, ProfileView, Record, Scope, now
from ._attempts import clear_attempt, expire, transition, upload_auth

PENDING = {"starting", "pending"}


def resolve_scope(scope: Scope):
    configured = load_profiles_config()
    profile = scope.profile or get_active_profile_name()
    if profile == "all" or (profile and profile not in configured):
        raise ValueError("Choose one configured Modal Profile")
    environment = configured.get(profile, {}).get("environment") or os.environ.get("MODAL_ENVIRONMENT", "main")
    client = get_client_for_profile(profile) if profile else None
    prefix = pool_prefix(os.environ.get("CODEX_PROFILE_VOLUME_PREFIX", ""), scope.testing)
    if not prefix:
        raise ValueError("CODEX_PROFILE_VOLUME_PREFIX is not configured")
    return profile, environment, client, prefix


def build_pool_view(
    modal_profile: str | None,
    environment: str,
    testing: bool,
    prefix: str,
    profiles: list,
    records_by_label: dict[str, Record],
) -> dict:
    """Assembles a PoolView payload from discovered Modal profiles and state records."""
    views = []
    for profile in profiles:
        row = records_by_label.get(profile.label) or Record()
        owner = profile.sandbox_name
        state = profile.state
        if row.lease:
            state = "login" if row.lease.startswith("login:") else "quota refresher"
            owner = "Codex login" if state == "login" else "Quota Refresher"
        views.append(ProfileView(**{
            **profile.status(),
            "state": state,
            "owner": owner,
            "account": row.account if profile.saved_login else None,
            "last_login_at": row.last_login_at,
            "attempt": row.attempt,
        }))
    return PoolView(
        modal_profile=modal_profile,
        environment=environment,
        testing=testing,
        volume_prefix=prefix,
        profiles=views,
    ).model_dump(mode="json")


class CodexStateMixin:
    def codex_profile_status_records(self, scope: dict, *, volume_ids: dict[str, str]) -> dict:
        """Reads Codex state records without Modal network calls; flags when durable reconciliation is needed."""
        with self._tx(read_only=True) as conn:
            Scope.model_validate(scope)
            current = now()
            records: dict[str, dict] = {}
            needs_reconcile = False
            for label, object_id in volume_ids.items():
                key = hashlib.sha256(object_id.encode()).hexdigest()
                row = self._db_get_codex_record(conn, key) or Record()
                if (row.lease and row.lease_until and current >= row.lease_until) or row.publication_digest:
                    needs_reconcile = True
                records[label] = row.model_dump(mode="json")
            return {"needs_reconcile": needs_reconcile, "records": records}

    def codex_profile_operation(self, action: str, scope: dict, **params):
        """Runs inside the sole state authority, including fenced volume writes.

        No worker may upload auth.json directly. Keeping validation and publication
        in this same operation prevents cancellation/expiry versus upload races.
        """
        with self._lock:
            target = Scope.model_validate(scope)
            if action in {"poll", "cancel", "worker_claim", "device", "fail"}:
                attempt_id = self._validate_id(params.get("attempt_id", ""))
                with self._tx(read_only=True) as conn:
                    index = self._db_get_codex_attempt(conn, attempt_id)
                effective = Scope(profile=target.profile or get_active_profile_name(), testing=target.testing)
                if not index or index.scope != effective.model_dump() or index.label != params.get("label"):
                    raise ValueError("Codex login attempt is no longer current")
                record_key = self._validate_id(index.record_key)
                with self._tx(read_only=True) as conn:
                    row = self._db_get_codex_record(conn, record_key)
                if row is None:
                    raise ValueError("Codex login attempt is unavailable")
                expire(self, record_key, row, now())
                return transition(self, action, row, record_key, None, params)
            modal_profile, environment, client, prefix = resolve_scope(target)
            if action == "reserve_sandbox" and params.get("expected_prefix", prefix) != prefix:
                raise ValueError("Codex profile prefix differs from the Factory Backend configuration")
            profiles = list_profiles(prefix, client, create=True, environment=environment)
            records = {}
            for profile in profiles:
                # Volume IDs identify the actual workspace/environment, including aliases.
                key = hashlib.sha256(profile.volume.object_id.encode()).hexdigest()
                with self._tx(read_only=True) as conn:
                    row = self._db_get_codex_record(conn, key) or Record()
                expire(self, key, row, now())
                if row.publication_digest:
                    # A lost upload response must never enable a competing writer.
                    try:
                        digest = hashlib.sha256(b"".join(profile.volume.read_file(AUTH_FILE))).hexdigest()
                    except Exception:
                        digest = None
                    if digest == row.publication_digest:
                        if row.publication_kind == "login":
                            row.account = row.publication_account
                            row.last_login_at = now()
                            clear_attempt(row.attempt, "succeeded")
                        row.lease = row.lease_until = row.publication_kind = row.publication_digest = row.publication_account = None
                        with self._tx() as conn:
                            self._db_put_codex_record(conn, key, row)
                records[profile.label] = (profile, key, row)

            def save(record_key, row):
                with self._tx() as conn:
                    self._db_put_codex_record(conn, record_key, row)

            def free(profile, row):
                return profile.state == "available" and row.lease is None and not row.publication_digest

            if action == "status":
                return build_pool_view(
                    modal_profile,
                    environment,
                    target.testing,
                    prefix,
                    profiles,
                    {label: item[2] for label, item in records.items()},
                )

            if action == "reserve_sandbox":
                choices = [item for label, item in records.items() if label in SANDBOX_LABELS and free(item[0], item[2])]
                choices.sort(key=lambda item: not item[0].saved_login)
                if not choices:
                    return None
                profile, _, _ = choices[0]
                profile.record(params["name"], params["app"], None)
                return {"label": profile.label, "prefix": prefix, "environment": environment, "volume_id": profile.volume.object_id}

            label = params.get("label")
            if label not in LABELS:
                raise ValueError("Choose Codex Profile A, B, or C")
            profile, key, row = records[label]
            if action == "refresh_owner":
                if label not in SANDBOX_LABELS:
                    raise ValueError("Only Codex Profiles A and C host sandboxes")
                if row.lease or row.publication_digest:
                    raise ValueError(f"Codex {label} has a login or quota refresh in progress")
                result, owner = release_owner(profile.volume, client, environment=environment)
                return {"label": label, "result": result, "owner": owner}

            if action == "start":
                if row.attempt and row.attempt.status in PENDING:
                    return {"attempt": row.attempt.model_dump(mode="json"), "dispatch": False}
                if not free(profile, row):
                    owner = profile.sandbox_name or ("Codex login" if row.lease and row.lease.startswith("login:")
                        else "Quota Refresher" if row.lease else profile.state)
                    raise ValueError(f"Codex {label} is unavailable: {owner}")
                current = now()
                row.attempt = Attempt(id=uuid4().hex, started_at=current, expires_at=current + timedelta(minutes=15))
                row.lease, row.lease_until = "login:" + row.attempt.id, row.attempt.expires_at
                index = AttemptIndex(record_key=key, scope=Scope(profile=modal_profile, testing=target.testing).model_dump(), label=label)
                with self._tx() as conn:
                    self._db_put_codex_attempt(conn, row.attempt.id, index)
                    self._db_put_codex_record(conn, key, row)
                return {"attempt": row.attempt.model_dump(mode="json"), "dispatch": True}

            if action == "quota_claim":
                if label != "B" or not free(profile, row):
                    raise ValueError("Codex B is unavailable: active or unknown owner, or login in progress")
                token = "quota:" + uuid4().hex
                row.lease, row.lease_until = token, now() + timedelta(minutes=12)
                save(key, row)
                return {"token": token, "profile": modal_profile, "environment": environment,
                        "prefix": prefix, "volume_id": profile.volume.object_id}
            if action in {"quota_publish", "quota_release"}:
                if row.lease != params["token"] or not row.lease.startswith("quota:"):
                    raise ValueError("Quota profile reservation is no longer valid")
                if action == "quota_publish":
                    if profile.state != "available":
                        raise ValueError("Codex B ownership changed; credentials were not written back")
                    deadline = row.lease_until
                    row.publication_kind = "quota"
                    row.publication_digest = hashlib.sha256(params["auth"]).hexdigest()
                    row.lease_until = None
                    save(key, row)
                    try:
                        upload_auth(profile.volume, params["auth"])
                    except Exception:
                        raise ValueError("Refreshed credential save is uncertain; Codex B remains reserved") from None
                    row.publication_kind = row.publication_digest = None
                    row.lease_until = deadline
                    save(key, row)
                else:
                    if row.publication_digest:
                        return False
                    row.lease = row.lease_until = None
                    save(key, row)
                return True

            if action == "publish" and profile.state != "available":
                raise ValueError("Codex profile ownership changed during login")
            return transition(self, action, row, key, profile.volume, params)
