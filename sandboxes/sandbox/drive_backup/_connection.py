"""The single Drive connection: OAuth app settings, consent, status, and disconnect."""

from __future__ import annotations

import secrets
from datetime import UTC, datetime
from typing import Any

from sandbox.config import resolve_factory_endpoint

from . import _state
from ._base import (
    CALLBACK_PATH,
    OAUTH_TTL_SECONDS,
    RETENTION,
    RETRY_SECONDS,
    BackupCryptoError,
    _account_or_empty,
    _close,
)
from ._google import FOLDER_NAME, DriveAuthError, DriveError, DriveRejected
from ._state import DriveBackupRecord, now_iso, parse_iso


class ConnectionMixin:
    def status(self) -> dict[str, Any]:
        record = _state.read(self.store)
        running = self._running(record)
        folder = (
            {
                "id": record.folder_id,
                "name": record.folder_name,
                "url": f"https://drive.google.com/drive/folders/{record.folder_id}",
            }
            if record.folder_id
            else None
        )
        return {
            "configured": record.configured,
            "client_id": record.client_id,
            "client_secret_set": bool(record.client_secret_encrypted),
            "connected": record.connected,
            "account": {
                "email": record.account_email,
                "name": record.account_name,
            }
            if record.account_email
            else None,
            "folder": folder,
            "redirect_uri": self._redirect_uri(),
            "recovery_passphrase_set": bool(record.passphrase_encrypted),
            "schedule": {
                "time_utc": "03:00",
                "retention": RETENTION,
                "retry_seconds": list(RETRY_SECONDS),
            },
            "running": running,
            "last_attempt_at": record.last_attempt_at,
            "last_success_at": record.last_success_at,
            "last_error": record.last_error,
            "failure_count": record.failure_count,
            "next_attempt_at": record.next_attempt_at,
            "last_prune_error": record.last_prune_error,
            "last_archive": {
                "id": record.last_archive_id,
                "name": record.last_archive_name,
                "created_at": record.last_archive_created_at,
            }
            if record.last_archive_name
            else None,
            "archive_count": record.archive_count,
        }


    def save_client(self, client_id: str, client_secret: str | None) -> dict[str, Any]:
        clean_id = (client_id or "").strip()
        if not clean_id or len(clean_id) > 512 or any(ch.isspace() for ch in clean_id):
            raise DriveRejected("Enter the Google OAuth client ID.")
        record = _state.read(self.store)
        if record.connected and record.client_id and record.client_id != clean_id:
            raise DriveRejected(
                "Disconnect Google Drive before changing the OAuth client."
            )
        secret = (client_secret or "").strip()
        if not secret and not record.client_secret_encrypted:
            raise DriveRejected("Enter the Google OAuth client secret.")
        if len(secret) > 4096:
            raise DriveRejected("The Google OAuth client secret is too long.")
        encrypted_secret = (
            self.cipher.encrypt_text(secret)
            if secret
            else record.client_secret_encrypted
        )

        def transition(current: DriveBackupRecord) -> None:
            current.client_id = clean_id
            current.client_secret_encrypted = encrypted_secret
            current.oauth_state = None
            current.oauth_verifier_encrypted = None
            current.oauth_redirect_uri = None
            current.oauth_started_at = None

        _state.modify(self.store, transition)
        return self.status()


    def begin_connect(self) -> dict[str, str]:
        record = _state.read(self.store)
        if not record.configured:
            raise DriveRejected("Add a Google OAuth client ID and secret first.")
        redirect_uri = self._redirect_uri()
        if not redirect_uri:
            raise DriveRejected(
                "The public Factory URL is not configured. Set APPS_BASE_DOMAIN or MODAL_SANDBOX_ENDPOINT_URL."
            )
        state = secrets.token_urlsafe(32)
        verifier = secrets.token_urlsafe(48)
        client = self._client(record)
        try:
            url = client.authorize_url(redirect_uri, state, verifier)
        finally:
            _close(client)
        verifier_encrypted = self.cipher.encrypt_text(verifier)

        def transition(current: DriveBackupRecord) -> None:
            current.oauth_state = state
            current.oauth_verifier_encrypted = verifier_encrypted
            current.oauth_redirect_uri = redirect_uri
            current.oauth_started_at = now_iso()

        _state.modify(self.store, transition)
        return {"authorize_url": url, "redirect_uri": redirect_uri}


    def complete_connect(self, code: str, state: str) -> dict[str, Any]:
        record = _state.read(self.store)
        started = parse_iso(record.oauth_started_at)
        if (
            not code
            or not state
            or not record.oauth_state
            or not secrets.compare_digest(state, record.oauth_state)
            or started is None
            or (datetime.now(UTC) - started).total_seconds()
            > OAUTH_TTL_SECONDS
        ):
            raise DriveAuthError(
                "The Google Drive connection request expired. Connect again."
            )
        verifier = self.cipher.decrypt_text(record.oauth_verifier_encrypted)
        redirect_uri = record.oauth_redirect_uri or self._redirect_uri()
        if not verifier or not redirect_uri:
            raise DriveAuthError(
                "The Google Drive connection request is incomplete. Connect again."
            )
        self._clear_oauth()

        client = self._client(record)
        try:
            payload = client.exchange_code(code, redirect_uri, verifier)
            refresh_token = str(payload.get("refresh_token") or "")
            if not refresh_token:
                raise DriveAuthError(
                    "Google did not return a refresh token. Connect again."
                )
            account = _account_or_empty(client)
            folder = client.ensure_folder(FOLDER_NAME)
        finally:
            _close(client)

        try:
            passphrase = self.cipher.decrypt_text(record.passphrase_encrypted)
        except BackupCryptoError:
            # The key file was lost or replaced. A new connection starts a new archive series; older
            # archives still open with the operator's independent recovery passphrase.
            passphrase = ""
        if not passphrase:
            passphrase = secrets.token_urlsafe(24)
            encrypted_passphrase = self.cipher.encrypt_text(passphrase)
        else:
            encrypted_passphrase = record.passphrase_encrypted
        encrypted_refresh = self.cipher.encrypt_text(refresh_token)
        next_attempt = self._iso(self._next_daily(self._now()))

        def transition(current: DriveBackupRecord) -> None:
            current.refresh_token_encrypted = encrypted_refresh
            current.account_email = account["email"] or None
            current.account_name = account["name"] or None
            current.folder_id = folder["id"]
            current.folder_name = folder["name"] or FOLDER_NAME
            current.connected_at = now_iso()
            current.passphrase_encrypted = encrypted_passphrase
            current.last_error = None
            current.failure_count = 0
            current.next_attempt_at = next_attempt
            current.last_prune_error = None

        _state.modify(self.store, transition)
        return self.status()


    def disconnect(self) -> dict[str, Any]:
        record = _state.read(self.store)
        if self._running(record):
            raise DriveRejected(
                "Wait for the running backup to finish before disconnecting."
            )
        if record.refresh_token_encrypted:
            try:
                client = self._client(record)
                try:
                    client.revoke()
                finally:
                    _close(client)
            except (DriveError, BackupCryptoError):
                pass

        def transition(current: DriveBackupRecord) -> None:
            current.refresh_token_encrypted = None
            current.account_email = None
            current.account_name = None
            current.folder_id = None
            current.folder_name = FOLDER_NAME
            current.connected_at = None
            current.oauth_state = None
            current.oauth_verifier_encrypted = None
            current.oauth_redirect_uri = None
            current.oauth_started_at = None
            current.next_attempt_at = None
            current.last_error = None
            current.failure_count = 0
            current.last_archive_id = None
            current.last_archive_name = None
            current.last_archive_created_at = None
            current.archive_count = None

        _state.modify(self.store, transition)
        return self.status()


    def recovery_passphrase(self) -> str:
        record = _state.read(self.store)
        passphrase = self.cipher.decrypt_text(record.passphrase_encrypted)
        if not passphrase:
            raise DriveRejected(
                "No Google Drive recovery passphrase has been created yet."
            )
        return passphrase


    def _clear_oauth(self) -> None:
        def transition(current: DriveBackupRecord) -> None:
            current.oauth_state = None
            current.oauth_verifier_encrypted = None
            current.oauth_redirect_uri = None
            current.oauth_started_at = None

        _state.modify(self.store, transition)


    def _redirect_uri(self) -> str:
        endpoint = resolve_factory_endpoint().rstrip("/")
        return f"{endpoint}{CALLBACK_PATH}" if endpoint else ""


