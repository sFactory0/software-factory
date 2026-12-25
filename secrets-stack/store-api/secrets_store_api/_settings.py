"""Settings for the Secrets Store API, read from the environment (ADR 0241).

`WEB_UI_USERNAME` and `WEB_UI_PASSWORD` are the same operator login the Factory Dashboard uses (ADR 0103).
`SECRETS_STORE_TOKEN` is the bearer token the Factory Backend presents for launch bundles; it never
reaches a sandbox.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
import os
from pathlib import Path

DEFAULT_DATABASE_PATH = "/opt/secrets-stack/data/secrets.db"
DEFAULT_KEY_PATH = "/opt/secrets-stack/keys/age.key"


@dataclass(frozen=True)
class Settings:
    database_path: Path
    key_path: Path
    operator_username: str | None
    operator_password: str | None
    bundle_token: str | None
    grant_secret: bytes | None = None

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> "Settings":
        env = os.environ if environ is None else environ
        return cls(
            database_path=Path(env.get("SECRETS_STORE_DB") or DEFAULT_DATABASE_PATH),
            key_path=Path(env.get("SECRETS_KEY_FILE") or DEFAULT_KEY_PATH),
            operator_username=env.get("WEB_UI_USERNAME") or None,
            operator_password=env.get("WEB_UI_PASSWORD") or None,
            bundle_token=env.get("SECRETS_STORE_TOKEN") or None,
            grant_secret=(env.get("SECRETS_GRANT_SECRET") or "").encode("utf-8") or None,
        )
