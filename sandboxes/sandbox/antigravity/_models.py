"""The Antigravity credential: the JSON in the Sign-in's one blob (``credentials.json``), and the clock it is judged by."""

from collections.abc import Mapping
from datetime import datetime, timezone

from pydantic import BaseModel, Field

from sandbox.providers import sign_in_blob_names

(BLOB,) = sign_in_blob_names("antigravity")


def now() -> float:
    return datetime.now(timezone.utc).timestamp()


class Credentials(BaseModel):
    """The blob's JSON. ``repr=False`` keeps each token and secret out of tracebacks and logs."""

    access_token: str = Field(default="", repr=False)
    refresh_token: str = Field(repr=False)
    expires_at: float = 0
    client_id: str
    client_secret: str = Field(repr=False)


def credentials_of(files: Mapping[str, bytes]) -> Credentials:
    """The credentials a lease holds. A blob that cannot be read means the Sign-in must be signed in again."""
    try:
        return Credentials.model_validate_json(files[BLOB])
    except (KeyError, ValueError):
        raise ValueError("The saved Antigravity credentials are unreadable. Sign in again.") from None


def blob_of(credentials: Credentials) -> dict[str, bytes]:
    """The files a save writes: exactly the Provider's blob names."""
    return {BLOB: credentials.model_dump_json().encode("utf-8")}
