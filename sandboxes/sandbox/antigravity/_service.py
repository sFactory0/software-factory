"""Deep account interface: identities, login fencing, shared refresh, and runtime exports."""

import threading
import uuid

from . import _native, _oauth, _state
from ._models import Account, Attempt, now, public_account

_locks: dict[tuple[str, str], threading.RLock] = {}
_locks_guard = threading.Lock()


class AccountService:
    def __init__(self, store=None):
        if store is None:
            from sandbox.apps._store import get_default_store
            store = get_default_store()
        self.store = store

    def accounts(self) -> list[Account]:
        return _state.read(self.store).accounts

    def view(self) -> dict:
        return {"accounts": [public_account(a) for a in self.accounts()]}

    def add(self, name: str) -> dict:
        name = self._name(name)
        def add(state):
            self._unique_name(state, name)
            account_id = uuid.uuid4().hex
            instance = "antigravity" if "antigravity" not in state.used_instances else f"antigravity-{_state.slug(name)}-{account_id[:8]}"
            row = Account(id=account_id, name=name, instance_id=instance, quota_key=instance)
            state.accounts.append(row)
            state.used_instances.append(instance)
            return public_account(row)
        return _state.modify(self.store, add)

    def rename(self, account_id: str, name: str) -> dict:
        name = self._name(name)
        def rename(state):
            self._unique_name(state, name, account_id)
            row = _state.account(state, account_id)
            row.name = name
            return public_account(row)
        return _state.modify(self.store, rename)

    def set_primary(self, account_id: str) -> dict:
        def promote(state):
            row = _state.account(state, account_id)
            state.accounts = [row, *[a for a in state.accounts if a.id != account_id]]
            return public_account(row)
        return _state.modify(self.store, promote)

    def remove(self, account_id: str) -> None:
        def remove(state):
            _state.account(state, account_id)
            state.accounts = [a for a in state.accounts if a.id != account_id]
        _state.modify(self.store, remove)

    def begin(self, account_id: str, *, dispatch=None) -> dict:
        binary = _native.cli_path()
        client_id, secret = _state.oauth_client()
        existing = _state.account(_state.read(self.store), account_id)
        if existing.imported and not existing.subject:
            # Bind imported identities before allowing replacement of their credentials.
            try:
                self.credentials(account_id, verify_identity=True)
            except _oauth.AuthenticationRequired:
                raise ValueError("The imported account expired before its Google identity could be verified. Remove this entry, then Add to sign in anew.") from None
        def begin(state):
            row = _state.account(state, account_id)
            if row.attempt and row.attempt.active:
                raise ValueError("An Antigravity login is already pending for this account.")
            row.attempt = Attempt(id=uuid.uuid4().hex, expires_at=now() + 15 * 60)
            return row.attempt.model_dump()
        attempt = _state.modify(self.store, begin)
        if dispatch is None:
            from sandbox.deployments._admission import start_background
            dispatch = lambda *args: start_background(_native.run_login, "Antigravity login", *args)
        try:
            dispatch(self.store, account_id, attempt["id"], binary, client_id, secret)
        except Exception:
            _native._update(self.store, account_id, attempt["id"], status="error", error="The login worker could not start.")
            raise ValueError("The Antigravity login worker could not start. Retry later.") from None
        return attempt

    def complete(self, account_id: str, attempt_id: str, value: str) -> dict:
        def complete(state):
            row = _state.account(state, account_id)
            attempt = row.attempt
            if not attempt or attempt.id != attempt_id or attempt.status != "waiting":
                raise ValueError("This login attempt is no longer accepting a code.")
            code = _native.submitted_code(value, attempt.authorization_url or "")
            attempt.status = "completing"
            return attempt.model_dump(), code
        attempt, code = _state.modify(self.store, complete)
        try:
            _native.submit(attempt_id, code)
        except ValueError:
            _native._update(self.store, account_id, attempt_id, status="error", error="The login worker was interrupted. Start a new attempt.")
            raise
        return attempt

    def cancel(self, account_id: str, attempt_id: str) -> dict:
        def cancel(state):
            row = _state.account(state, account_id)
            if not row.attempt or row.attempt.id != attempt_id:
                raise ValueError("Login attempt not found.")
            if row.attempt.active:
                row.attempt.status = "cancelled"
            return public_account(row)
        return _state.modify(self.store, cancel)

    def publish(self, account_id, attempt_id, credentials, subject, email) -> bool:
        for other in self.accounts():
            if other.id != account_id and other.imported and other.credentials and not other.subject:
                self.credentials(other.id, verify_identity=True)
        def publish(state):
            row = next((a for a in state.accounts if a.id == account_id), None)
            if not row or not row.attempt or row.attempt.id != attempt_id or not row.attempt.active:
                return False
            if row.subject and row.subject != subject:
                row.attempt.status, row.attempt.error = "error", "Sign in with the same Google account, or use Add for a different account."
                return False
            if any(a.id != account_id and a.subject == subject for a in state.accounts):
                row.attempt.status, row.attempt.error = "error", "This Google account is already saved in Antigravity Profiles."
                return False
            row.credentials, row.subject, row.email = credentials, subject, email
            row.sign_in_required = False
            row.version += 1
            row.attempt.status = "success"
            return True
        return _state.modify(self.store, publish)

    def credentials(self, account_id: str, *, verify_identity=False):
        key = (str(self.store.db_path), account_id)
        with _locks_guard:
            lock = _locks.setdefault(key, threading.RLock())
        with lock:
            row = _state.account(_state.read(self.store), account_id)
            if not row.credentials or row.sign_in_required:
                raise _oauth.AuthenticationRequired("Antigravity sign-in is required. Open Antigravity Profiles.")
            try:
                credentials = row.credentials
                if credentials.expires_at <= now() + 60:
                    credentials = _oauth.refresh(credentials)
                    # Keep rotation even if the subsequent identity lookup is unavailable.
                    credentials = self._save_refresh(row, credentials, None)
                identity = _oauth.identity(credentials.access_token) if not row.subject or verify_identity else None
            except _oauth.AuthenticationRequired:
                self._save_refresh(row, None, None)
                raise
            return self._save_refresh(row, credentials, identity)

    def _save_refresh(self, snapshot, credentials, identity):
        def save(state):
            row = next((a for a in state.accounts if a.id == snapshot.id), None)
            if row is None or row.version != snapshot.version:
                raise ValueError("The Antigravity account changed during authentication. Retry the operation.")
            if credentials is None:
                row.sign_in_required = True
                return None
            if identity:
                subject, email = identity
                if row.subject and row.subject != subject or any(a.id != row.id and a.subject == subject for a in state.accounts):
                    raise ValueError("The imported Google account conflicts with an existing Antigravity account.")
                row.subject, row.email = subject, email
            row.credentials = credentials
            row.sign_in_required = False
            return credentials.model_copy(deep=True)
        return _state.modify(self.store, save)

    def export(self) -> list[dict]:
        # Host storage is authoritative, including the empty collection after removal.
        return [{"name": a.name, "instance_id": a.instance_id, "token": a.credentials.refresh_token,
                 "client_id": a.credentials.client_id, "client_secret": a.credentials.client_secret}
                for a in self.accounts() if a.credentials and not a.sign_in_required]

    @staticmethod
    def _name(name):
        name = name.strip()
        if not name or len(name) > 80 or any(ord(c) < 32 for c in name):
            raise ValueError("Account name must contain 1–80 printable characters.")
        return name

    @staticmethod
    def _unique_name(state, name, account_id=None):
        if any(a.id != account_id and a.name.casefold() == name.casefold() for a in state.accounts):
            raise ValueError("An Antigravity account with this name already exists.")


def recover_interrupted_logins(store):
    def recover(state):
        for row in state.accounts:
            if row.attempt and row.attempt.active:
                row.attempt.status = "error"
                row.attempt.error = "The backend restarted. Start a new login attempt."
    _state.modify(store, recover)
