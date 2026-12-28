"""Staging Credentials file (``staging.env``) in a repository's environment records folder.

ADR 0136 and ADR 0182: a repository's Resource Plane credentials live in ``env/<repo>/staging.env`` among the
repository environment records, encrypted with SOPS. Only ``deploy-app`` and an explicit operator pull read it.
Sandbox bundles, environment-map delivery and clone helpers never do (``sandbox.env_store`` refuses the name),
and only an explicit operator write or the host staging-key migration writes it.

Nothing here puts a value into an exception message or a log line.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import os
from pathlib import Path
import re
import tempfile
from typing import Any
from urllib.parse import parse_qsl, urlsplit

from sandbox.config_store import (
    CentralConfigStore,
    ConfigStoreError,
    ConfigStoreHTTPError,
    DEFAULT_CONFIG_REPO,
)

STAGING_ENV_NAME = "staging.env"
_ENV_PREFIX = "env"
_FILE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")


@dataclass(frozen=True)
class StagingCredentialKey:
    """One environment key written by Resource Plane provisioning."""

    name: str


# Credential names belong here once; consumers interpret these entries without name-specific branches.
DATABASE_URL_KEY = StagingCredentialKey("DATABASE_URL")
RESOURCE_PLANE_DATABASE_URL_MARKER = ("sslrootcert", "ca.crt")
OBJECT_STORAGE_KEYS = (
    StagingCredentialKey("AWS_ACCESS_KEY_ID"),
    StagingCredentialKey("AWS_SECRET_ACCESS_KEY"),
    StagingCredentialKey("AWS_ENDPOINT_URL_S3"),
    StagingCredentialKey("AWS_REGION"),
    StagingCredentialKey("S3_BUCKET_NAME"),
)
STAGING_CREDENTIAL_KEYS = (DATABASE_URL_KEY, *OBJECT_STORAGE_KEYS)


def has_resource_plane_database_url_marker(value: str) -> bool:
    """Return whether a database URL query contains the Resource Plane CA marker."""
    try:
        query = parse_qsl(urlsplit(value.strip()).query, keep_blank_values=True)
    except ValueError:
        return False
    return RESOURCE_PLANE_DATABASE_URL_MARKER in query


def is_resource_plane_credential(key: str, value: str, hosts: set[str]) -> bool:
    """Apply the shared push/report rule: Resource Plane host, or the issued database URL marker."""
    if key == DATABASE_URL_KEY.name and has_resource_plane_database_url_marker(value):
        return True
    try:
        host = urlsplit(value.strip()).hostname
    except ValueError:
        return False
    return bool(host and host.lower().rstrip(".") in hosts)

Decrypt = Callable[[str], str]
Encrypt = Callable[[str], str]


class StagingEnvError(RuntimeError):
    """A Staging Credentials operation failed. The message never contains a credential value."""


class StagingEnvConflict(StagingEnvError):
    """``staging.env`` changed (or appeared) between the read and the conditional write."""


def resolve_staging_age_key(explicit_key: str | None = None) -> tuple[str, str]:
    """Return the Staging Key and its derived recipient, without consulting default Age settings."""
    key = explicit_key.strip() if explicit_key and explicit_key.strip() else None
    if key is None:
        from sandbox import host_config

        if host_config.on_factory_host():
            from sandbox.host_config import HostConfig

            key = HostConfig().resolve("staging_age_private_key") or None
        else:
            key = os.environ.get("STAGING_AGE_PRIVATE_KEY")
            key = key.strip() if key and key.strip() else None
    if not key:
        raise StagingEnvError(
            "Staging Key is missing. Configure staging_age_private_key in Host Configuration "
            "or set STAGING_AGE_PRIVATE_KEY."
        )
    try:
        from pyrage.x25519 import Identity

        return key, str(Identity.from_str(key).to_public())
    except Exception:  # noqa: BLE001 - parser errors must not expose the private key
        raise StagingEnvError("Configured Staging Key (staging_age_private_key / STAGING_AGE_PRIVATE_KEY) is malformed.") from None


def is_staging_env_name(filename: str | os.PathLike[str]) -> bool:
    """True for any spelling of the staging file name: any directory part, any letter case."""
    base = str(filename).replace("\\", "/").rsplit("/", 1)[-1]
    return base.strip().lower() == STAGING_ENV_NAME


def staging_env_path(repo: str) -> str:
    return f"{_ENV_PREFIX}/{_checked_repo(repo)}/{STAGING_ENV_NAME}"


def _checked_repo(repo: str) -> str:
    from sandbox.environment_records._validation import validate_repo_name

    return validate_repo_name(repo)


@dataclass(frozen=True)
class StagingEnv:
    """The decrypted file and the version it was read at (``sha`` is None when the file does not exist)."""

    values: dict[str, str]
    sha: str | None


def _sops_decrypt(age_key: str | None) -> Decrypt:
    def decrypt(ciphertext: str) -> str:
        from sandbox.env_store import decrypt_sops_payload

        return decrypt_sops_payload(ciphertext, age_private_key=age_key, target_filename=STAGING_ENV_NAME)

    return decrypt


def _sops_encrypt(recipient: str | None, *, age_key: str | None = None) -> Encrypt:
    def encrypt(plaintext: str) -> str:
        from sandbox.env_store_push import resolve_age_recipient, run_sops_encrypt

        # The plaintext only ever touches a 0600 temporary file that is removed immediately.
        fd, src_name = tempfile.mkstemp(suffix=".env")
        src, out = Path(src_name), Path(src_name + ".enc")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(plaintext)
            run_sops_encrypt(
                src, out, resolve_age_recipient(recipient, age_key=age_key),
                filename_override=STAGING_ENV_NAME,
            )
            return out.read_text(encoding="utf-8")
        finally:
            src.unlink(missing_ok=True)
            out.unlink(missing_ok=True)

    return encrypt


_SOPS_RECIPIENT = re.compile(r"^\s*sops_age__list_\d+__map_recipient\s*=\s*(age1[0-9a-z]+)\s*$", re.MULTILINE)


def _staging_decrypt_error(name: str, repo: str, ciphertext: str, exc: Exception, recipient: str) -> StagingEnvError:
    """Explain a staging decryption failure from SOPS's cleartext age recipient metadata."""
    recipients = _SOPS_RECIPIENT.findall(ciphertext)
    if not recipients:
        return StagingEnvError(f"{name} for {repo} could not be decrypted ({type(exc).__name__}).")
    if recipient in recipients:
        return StagingEnvError(
            f"{name} for {repo} could not be read with this Staging Key (the file may be damaged; "
            f"{type(exc).__name__})."
        )
    return StagingEnvError(
        f"{name} for {repo} is encrypted to {recipients[0][:12]}..., but this Staging Key is "
        f"{recipient[:12]}...; they differ. The Staging Key's public half is shown in the Factory Dashboard "
        "under Settings (Host Configuration). A factory-repository sandbox launched before the key was set or "
        "rotated keeps its old environment until it is relaunched."
    )


def read_staging_env(
    store: CentralConfigStore, repo: str, *, age_key: str | None = None, decrypt: Decrypt | None = None,
) -> StagingEnv:
    """Read and decrypt ``env/<repo>/staging.env``; a missing file is an empty ``StagingEnv`` with ``sha=None``."""
    from sandbox import secrets_store
    from sandbox.secrets_store._envtext import parse as parse_text

    stored = store.read(staging_env_path(repo))
    if stored is None:
        return StagingEnv({}, None)
    if secrets_store.enabled():
        return StagingEnv(parse_text(stored.content.decode("utf-8")), stored.sha)
    from sandbox.env_store import parse_env_text

    ciphertext = ""
    recipient = None
    try:
        ciphertext = stored.content.decode("utf-8")
        if decrypt is not None:
            plaintext = decrypt(ciphertext)
        else:
            key, recipient = resolve_staging_age_key(age_key)
            plaintext = _sops_decrypt(key)(ciphertext)
    except Exception as exc:  # noqa: BLE001 - sops stderr and decoder errors may echo content
        if isinstance(exc, StagingEnvError):
            raise
        if recipient is None:
            try:
                recipient = resolve_staging_age_key(age_key)[1]
            except StagingEnvError:
                raise
        raise _staging_decrypt_error(STAGING_ENV_NAME, repo, ciphertext, exc, recipient) from None
    return StagingEnv(parse_env_text(plaintext), stored.sha)


def write_staging_env(
    store: CentralConfigStore, repo: str, values: dict[str, str], *, expected_sha: str | None,
    age_key: str | None = None,
    encrypt: Encrypt | None = None, message: str | None = None,
) -> None:
    """Encrypt and write conditionally: ``expected_sha=None`` creates only, otherwise replaces that exact version."""
    from sandbox import secrets_store
    from sandbox.env_store import is_encrypted_sops_payload, serialize_env_dict

    path = staging_env_path(repo)
    plaintext = serialize_env_dict(values)
    if secrets_store.enabled():
        # The Secrets Store encrypts on intake, so the Factory route receives plain text (ADR 0241).
        try:
            store.write(path, plaintext.encode("utf-8"), message or f"chore({repo}): update {STAGING_ENV_NAME}",
                        expected_sha=expected_sha)
        except ConfigStoreHTTPError as exc:
            raise StagingEnvError(f"Could not write {STAGING_ENV_NAME} for {repo} (HTTP {exc.status}).") from None
        except ConfigStoreError as exc:
            raise StagingEnvError(f"Could not write {STAGING_ENV_NAME} for {repo}: {exc}") from None
        return
    try:
        key, staging_recipient = resolve_staging_age_key(age_key)
        ciphertext = (encrypt or _sops_encrypt(staging_recipient, age_key=key))(plaintext)
    except Exception as exc:  # noqa: BLE001
        if isinstance(exc, StagingEnvError):
            raise
        raise StagingEnvError(f"Could not encrypt {STAGING_ENV_NAME} for {repo} ({type(exc).__name__}).") from None
    # Never commit anything that could be plaintext: it must look like SOPS output and hide every longer value.
    if not is_encrypted_sops_payload(ciphertext) or any(len(v) >= 8 and v in ciphertext for v in values.values()):
        raise StagingEnvError(f"Refusing to write {STAGING_ENV_NAME} for {repo}: encryption output was not trusted.")
    try:
        store.write(path, ciphertext.encode("utf-8"), message or f"chore({repo}): update {STAGING_ENV_NAME}",
                    expected_sha=expected_sha)
    except ConfigStoreHTTPError as exc:
        if exc.creation_collision:
            raise StagingEnvConflict(
                f"{STAGING_ENV_NAME} for {repo} changed while it was being written; nothing was overwritten. Run again."
            ) from None
        raise StagingEnvError(f"Could not write {STAGING_ENV_NAME} for {repo} (HTTP {exc.status}).") from None
    except ConfigStoreError as exc:
        raise StagingEnvError(f"Could not write {STAGING_ENV_NAME} for {repo}: {exc}") from None


def _open_env_store() -> Any:
    """The repository environment record store holding ``env/<repo>/`` (ADR 0182)."""
    from sandbox.environment_records._remote_store import open_project_record_store

    return open_project_record_store()


def read_staging_values(
    owner: str, token: str, repo: str, *, age_key: str | None = None, config_repo: str = DEFAULT_CONFIG_REPO,
    store: CentralConfigStore | None = None, decrypt: Decrypt | None = None,
) -> dict[str, str]:
    """The decrypted staging values for ``deploy-app`` and the explicit pull; empty when the project has none."""
    return read_staging_env(store or _open_env_store(), repo,
                            age_key=age_key, decrypt=decrypt).values


def read_env_file_text(
    owner: str, token: str, repo: str, name: str, *, age_key: str | None = None,
    config_repo: str = DEFAULT_CONFIG_REPO, store: CentralConfigStore | None = None, decrypt: Decrypt | None = None,
) -> str | None:
    """Decrypted text of one named file in ``env/<repo>/``: the explicit operator pull (ADR 0136). None if absent."""
    from sandbox.env_store import decrypt_sops_payload, resolve_age_key

    if not _FILE_NAME.fullmatch(name) or name == "env.map":
        raise ValueError("--name must be a plain file name in the repository's config folder (not env.map).")
    stored = (store or _open_env_store()).read(f"{_ENV_PREFIX}/{_checked_repo(repo)}/{name}")
    if stored is None:
        return None
    text = ""
    recipient = None
    from sandbox import secrets_store

    if secrets_store.enabled():
        return stored.content.decode("utf-8")
    try:
        text = stored.content.decode("utf-8")
        if decrypt is not None:
            return decrypt(text)
        if is_staging_env_name(name):
            key, recipient = resolve_staging_age_key(age_key)
        else:
            key = resolve_age_key(age_key)
        return decrypt_sops_payload(text, age_private_key=key, target_filename=name)
    except Exception as exc:  # noqa: BLE001 - sops stderr may echo content
        if isinstance(exc, StagingEnvError):
            raise
        if is_staging_env_name(name):
            if recipient is None:
                try:
                    recipient = resolve_staging_age_key(age_key)[1]
                except StagingEnvError:
                    raise
            raise _staging_decrypt_error(name, repo, text, exc, recipient) from None
        raise StagingEnvError(f"Could not decrypt {name} for {repo} ({type(exc).__name__}).") from None


@dataclass(frozen=True)
class MergeResult:
    values: dict[str, str]
    added: tuple[str, ...]
    kept: tuple[str, ...]
    replaced: tuple[str, ...]

    @property
    def changed(self) -> bool:
        return bool(self.added or self.replaced)


def merge_staging_values(
    existing: dict[str, str], desired: dict[str, str], *, overwrite: frozenset[str] = frozenset(),
) -> MergeResult:
    """Add missing keys; an existing key keeps its value unless it is named in ``overwrite``.

    Keys in ``existing`` that are not in ``desired`` (an operator's own entries) are always preserved.
    """
    values = dict(existing)
    added: list[str] = []
    kept: list[str] = []
    replaced: list[str] = []
    for key, value in desired.items():
        if key not in existing:
            values[key] = value
            added.append(key)
        elif existing[key] == value:
            continue
        elif key in overwrite:
            values[key] = value
            replaced.append(key)
        else:
            kept.append(key)
    return MergeResult(values, tuple(added), tuple(kept), tuple(replaced))
