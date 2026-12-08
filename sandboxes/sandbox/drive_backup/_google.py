"""Minimal Google OAuth 2.0 and Drive v3 client for the dedicated backup folder.

Only ``drive.file`` is requested. Every file operation is scoped to the stored folder ID, checked again from the
file's own parent metadata before a download or delete, so a malformed or forged file ID cannot reach elsewhere.
"""

from __future__ import annotations

import hashlib
import time
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlencode

import httpx

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
DRIVE_API = "https://www.googleapis.com/drive/v3"
UPLOAD_API = "https://www.googleapis.com/upload/drive/v3"
SCOPE = "https://www.googleapis.com/auth/drive.file"
FOLDER_NAME = "Software Factory Backups"
ARCHIVE_PREFIX = "software-factory-usage-"
ARCHIVE_SUFFIX = ".tar.gz.age"
APP_KIND = "software-factory-t3-usage"


class DriveError(RuntimeError):
    """A safe, operator-readable Drive failure; no token or response body is included."""

    retryable = False


class DriveAuthError(DriveError):
    """The connection or OAuth app is no longer usable; the operator must reconnect."""


class DriveUnavailable(DriveError):
    """A temporary Google or network failure; the scheduler may retry."""

    retryable = True


class DriveRejected(DriveError):
    """Google refused the request because of an invalid or forbidden value."""


def archive_name(now: datetime | None = None) -> str:
    moment = now or datetime.now(UTC)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return f"{ARCHIVE_PREFIX}{moment.astimezone(UTC).strftime('%Y-%m-%dT%H%M%SZ')}{ARCHIVE_SUFFIX}"


def is_archive_name(name: str) -> bool:
    if not (name.startswith(ARCHIVE_PREFIX) and name.endswith(ARCHIVE_SUFFIX)):
        return False
    stamp = name[len(ARCHIVE_PREFIX) : -len(ARCHIVE_SUFFIX)]
    try:
        datetime.strptime(stamp, "%Y-%m-%dT%H%M%SZ")
    except ValueError:
        return False
    return True


class GoogleDriveClient:
    def __init__(
        self,
        client_id: str,
        client_secret: str,
        *,
        http: httpx.Client | None = None,
        clock=time.time,
    ) -> None:
        self.client_id = client_id
        self.client_secret = client_secret
        self._http = http or httpx.Client(timeout=60.0, follow_redirects=True)
        self._clock = clock
        self._refresh_token: str | None = None
        self._access_token: str | None = None
        self._access_expires_at = 0.0

    def close(self) -> None:
        self._http.close()

    def set_refresh_token(self, token: str) -> None:
        self._refresh_token = token
        self._access_token = None
        self._access_expires_at = 0.0

    def authorize_url(self, redirect_uri: str, state: str, code_verifier: str) -> str:
        challenge = _challenge(code_verifier)
        query = urlencode(
            {
                "client_id": self.client_id,
                "redirect_uri": redirect_uri,
                "response_type": "code",
                "scope": SCOPE,
                "access_type": "offline",
                "prompt": "consent",
                "include_granted_scopes": "true",
                "state": state,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
            }
        )
        return f"{AUTH_URL}?{query}"

    def exchange_code(
        self, code: str, redirect_uri: str, code_verifier: str
    ) -> dict[str, Any]:
        payload = self._token_request(
            {
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": redirect_uri,
                "code_verifier": code_verifier,
            }
        )
        granted = str(payload.get("scope") or "")
        if SCOPE not in granted.split():
            raise DriveAuthError("Google did not grant the Drive file scope.")
        refresh = payload.get("refresh_token")
        if not isinstance(refresh, str) or not refresh:
            raise DriveAuthError(
                "Google did not return a refresh token. Disconnect the app from your Google Account, then connect again."
            )
        self.set_refresh_token(refresh)
        self._set_access_token(payload)
        return payload

    def _token_request(self, fields: dict[str, str]) -> dict[str, Any]:
        data = {
            "client_id": self.client_id,
            "client_secret": self.client_secret,
            **fields,
        }
        try:
            response = self._http.post(
                TOKEN_URL, data=data, headers={"Accept": "application/json"}
            )
        except httpx.HTTPError as exc:
            raise DriveUnavailable(
                "Google's sign-in service could not be reached."
            ) from exc
        if response.status_code >= 500 or response.status_code == 429:
            raise DriveUnavailable(
                "Google's sign-in service is temporarily unavailable."
            )
        if response.status_code >= 400:
            raise DriveAuthError("Google rejected the Drive authorization.")
        try:
            payload = response.json()
        except ValueError as exc:
            raise DriveUnavailable(
                "Google's sign-in service returned an unreadable response."
            ) from exc
        if not isinstance(payload, dict):
            raise DriveUnavailable(
                "Google's sign-in service returned an unreadable response."
            )
        return payload

    def _set_access_token(self, payload: dict[str, Any]) -> None:
        token = payload.get("access_token")
        if not isinstance(token, str) or not token:
            raise DriveAuthError("Google did not return an access token.")
        try:
            lifetime = int(payload.get("expires_in") or 3600)
        except (TypeError, ValueError):
            lifetime = 3600
        self._access_token = token
        self._access_expires_at = self._clock() + max(60, lifetime - 60)

    def _access(self, *, force: bool = False) -> str:
        if not force and self._access_token and self._clock() < self._access_expires_at:
            return self._access_token
        if not self._refresh_token:
            raise DriveAuthError("Google Drive is not connected.")
        payload = self._token_request(
            {"grant_type": "refresh_token", "refresh_token": self._refresh_token}
        )
        self._set_access_token(payload)
        return self._access_token or ""

    def _request(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        json: dict[str, Any] | None = None,
        content: bytes | None = None,
        headers: dict[str, str] | None = None,
        retry_auth: bool = True,
    ) -> httpx.Response:
        request_headers = {
            "Authorization": f"Bearer {self._access()}",
            **(headers or {}),
        }
        try:
            response = self._http.request(
                method,
                url,
                params=params,
                json=json,
                content=content,
                headers=request_headers,
            )
        except httpx.HTTPError as exc:
            raise DriveUnavailable("Google Drive could not be reached.") from exc
        if response.status_code == 401 and retry_auth:
            self._access(force=True)
            return self._request(
                method,
                url,
                params=params,
                json=json,
                content=content,
                headers=headers,
                retry_auth=False,
            )
        if response.status_code in (401, 403):
            raise DriveAuthError("Google Drive refused access. Reconnect Google Drive.")
        if response.status_code == 404:
            raise DriveRejected("The Google Drive item was not found.")
        if response.status_code == 429 or response.status_code >= 500:
            raise DriveUnavailable("Google Drive is temporarily unavailable.")
        if response.status_code >= 400:
            raise DriveRejected("Google Drive rejected the request.")
        return response

    @staticmethod
    def _json(response: httpx.Response) -> dict[str, Any]:
        try:
            value = response.json()
        except ValueError as exc:
            raise DriveUnavailable(
                "Google Drive returned an unreadable response."
            ) from exc
        if not isinstance(value, dict):
            raise DriveUnavailable("Google Drive returned an unreadable response.")
        return value

    def get_account(self) -> dict[str, str]:
        response = self._request(
            "GET",
            f"{DRIVE_API}/about",
            params={"fields": "user(emailAddress,displayName)"},
        )
        user = self._json(response).get("user") or {}
        if not isinstance(user, dict):
            user = {}
        return {
            "email": str(user.get("emailAddress") or ""),
            "name": str(user.get("displayName") or ""),
        }

    def ensure_folder(self, name: str = FOLDER_NAME) -> dict[str, str]:
        query = (
            f"name = '{_escape(name)}' and mimeType = 'application/vnd.google-apps.folder' "
            "and trashed = false"
        )
        response = self._request(
            "GET",
            f"{DRIVE_API}/files",
            params={
                "q": query,
                "spaces": "drive",
                "fields": "files(id,name,webViewLink)",
                "pageSize": 10,
            },
        )
        for item in self._json(response).get("files") or []:
            if isinstance(item, dict) and item.get("id"):
                return _folder(item)
        created = self._request(
            "POST",
            f"{DRIVE_API}/files",
            params={"fields": "id,name,webViewLink"},
            json={
                "name": name,
                "mimeType": "application/vnd.google-apps.folder",
                "appProperties": {"kind": APP_KIND, "role": "folder"},
            },
        )
        folder = _folder(self._json(created))
        if not folder["id"]:
            raise DriveUnavailable("Google Drive did not return the backup folder.")
        return folder

    def list_archives(self, folder_id: str) -> list[dict[str, Any]]:
        archives: list[dict[str, Any]] = []
        page_token: str | None = None
        while True:
            params: dict[str, Any] = {
                "q": f"'{_escape(folder_id)}' in parents and trashed = false",
                "spaces": "drive",
                "fields": "nextPageToken,files(id,name,size,createdTime,modifiedTime,md5Checksum,appProperties)",
                "pageSize": 1000,
                "orderBy": "createdTime desc",
            }
            if page_token:
                params["pageToken"] = page_token
            response = self._request("GET", f"{DRIVE_API}/files", params=params)
            payload = self._json(response)
            for item in payload.get("files") or []:
                if isinstance(item, dict) and is_archive_name(
                    str(item.get("name") or "")
                ):
                    archives.append(_archive(item))
            page_token = payload.get("nextPageToken")
            if not page_token:
                break
        return archives

    def upload_archive(self, folder_id: str, name: str, data: bytes) -> dict[str, Any]:
        if not is_archive_name(name):
            raise DriveRejected("The backup archive name is invalid.")
        metadata = {
            "name": name,
            "mimeType": "application/octet-stream",
            "parents": [folder_id],
            "appProperties": {"kind": APP_KIND, "layout": "records-1"},
        }
        initiated = self._request(
            "POST",
            f"{UPLOAD_API}/files",
            params={
                "uploadType": "resumable",
                "fields": "id,name,size,createdTime,md5Checksum",
            },
            json=metadata,
            headers={
                "X-Upload-Content-Type": "application/octet-stream",
                "X-Upload-Content-Length": str(len(data)),
            },
        )
        location = initiated.headers.get("Location")
        if not location:
            raise DriveUnavailable("Google Drive did not start the upload.")
        local_md5 = hashlib.md5(data).hexdigest()
        uploaded = self._request(
            "PUT",
            location,
            content=data,
            headers={
                "Content-Type": "application/octet-stream",
                "Content-Length": str(len(data)),
                "Content-Range": f"bytes 0-{len(data) - 1}/{len(data)}",
            },
        )
        result = _archive(self._json(uploaded))
        remote_md5 = str(result.get("md5_checksum") or "").lower()
        if remote_md5 and remote_md5 != local_md5:
            try:
                self._delete_verified(folder_id, result["id"])
            except DriveError:
                pass
            raise DriveUnavailable("The uploaded backup failed its integrity check.")
        return result

    def download_archive(
        self, folder_id: str, file_id: str
    ) -> tuple[dict[str, Any], bytes]:
        item = self._verified_archive(folder_id, file_id)
        response = self._request(
            "GET",
            f"{DRIVE_API}/files/{_escape(file_id)}",
            params={"alt": "media"},
        )
        data = response.content
        remote_md5 = str(item.get("md5_checksum") or "").lower()
        if remote_md5 and remote_md5 != hashlib.md5(data).hexdigest():
            raise DriveUnavailable("The downloaded backup failed its integrity check.")
        return item, data

    def delete_archive(self, folder_id: str, file_id: str) -> None:
        self._delete_verified(folder_id, file_id)

    def _delete_verified(self, folder_id: str, file_id: str) -> None:
        self._verified_archive(folder_id, file_id)
        self._request("DELETE", f"{DRIVE_API}/files/{_escape(file_id)}")

    def _verified_archive(self, folder_id: str, file_id: str) -> dict[str, Any]:
        response = self._request(
            "GET",
            f"{DRIVE_API}/files/{_escape(file_id)}",
            params={
                "fields": "id,name,parents,size,createdTime,md5Checksum",
                "supportsAllDrives": "true",
            },
        )
        item = _archive(self._json(response))
        parents = item.get("parents") or []
        if folder_id not in parents:
            raise DriveRejected(
                "That file is not in the Software Factory Backups folder."
            )
        if not is_archive_name(str(item.get("name") or "")):
            raise DriveRejected("That file is not a Software Factory usage backup.")
        return item

    def revoke(self) -> None:
        if not self._refresh_token:
            return
        try:
            self._http.post(REVOKE_URL, data={"token": self._refresh_token})
        except httpx.HTTPError:
            pass


def _challenge(verifier: str) -> str:
    import base64

    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("'", "\\'")


def _folder(item: dict[str, Any]) -> dict[str, str]:
    folder_id = str(item.get("id") or "")
    name = str(item.get("name") or FOLDER_NAME)
    link = str(
        item.get("webViewLink")
        or (f"https://drive.google.com/drive/folders/{folder_id}" if folder_id else "")
    )
    return {"id": folder_id, "name": name, "url": link}


def _archive(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(item.get("id") or ""),
        "name": str(item.get("name") or ""),
        "size": int(item.get("size") or 0)
        if str(item.get("size") or "0").isdigit()
        else 0,
        "created_time": str(item.get("createdTime") or item.get("modifiedTime") or ""),
        "md5_checksum": str(item.get("md5Checksum") or ""),
        "parents": list(item.get("parents") or []),
        "app_properties": dict(item.get("appProperties") or {}),
    }
