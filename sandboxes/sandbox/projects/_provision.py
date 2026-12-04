"""``projects provision``: create a Factory Project's Resource Plane resources and record their Staging Credentials.

ADR 0138 step 3, ADR 0136 and ADR 0139. Resources are created through the same internals as ``create-db`` and
``create-s3``. Their credentials go only to ``env/<repo>/staging.env`` in the Central Config Store, written
conditionally, and never to a local ``.env``. A second run returns the existing resources and leaves existing
``staging.env`` values unchanged unless asked. No value appears in the report or in an error message.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
import re
import secrets
from typing import Any

from sandbox.app_deploy._config import rewrite_sslrootcert
from sandbox.config_store import CentralConfigStore
from sandbox.db_host import create_database_connection
from sandbox.db_host_client import DbHostClient
from sandbox.projects._manifest import ProjectManifestStore, validate_repo_name
from sandbox.s3_host import create_s3_bucket, s3_env_vars, validate_bucket_name
from sandbox.staging_env import (
    DATABASE_URL_KEY,
    STAGING_ENV_NAME,
    MergeResult,
    StagingEnvError,
    merge_staging_values,
    read_staging_env,
    write_staging_env,
    resolve_staging_age_key,
)

# Provisioning order matters only for readable output; ``auth`` needs the database key to exist.
PROVISIONABLE_FEATURES = ("database", "object-storage", "auth")
AUTH_SECRET_KEY = "BETTER_AUTH_SECRET"
ALLOWLIST_KEY = "SIGNUP_ALLOWLIST"
_DATABASE_NAME = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")
_EMAIL = re.compile(r"^[^@\s,;'\"]+@[^@\s,;'\"]+\.[^@\s,;'\"]+$")
_MIN_SECRET_VALUE = 6


class ProvisionError(RuntimeError):
    """Provisioning stopped. The message never contains a credential value."""


@dataclass(frozen=True)
class ResourceOutcome:
    feature: str
    kind: str
    name: str
    created: bool


@dataclass(frozen=True)
class ProvisionReport:
    repo: str
    resource_plane_project: str
    resources: tuple[ResourceOutcome, ...]
    merge: MergeResult
    wrote_staging_env: bool


def database_name_for(repo: str) -> str:
    """The repository's database name: hyphens to underscores (ADR 0138). Names this cannot represent are refused."""
    name = repo.replace("-", "_")
    if not _DATABASE_NAME.fullmatch(name):
        raise ProvisionError(
            f"Cannot derive a database name from '{repo}' (hyphens become underscores, then lowercase letters, "
            "digits and underscores only, not starting with a digit)."
        )
    return name


def bucket_name_for(repo: str) -> str:
    """The repository's bucket name: the repository name itself. Names that are not valid bucket names are refused."""
    try:
        return validate_bucket_name(repo)
    except ValueError as exc:
        raise ProvisionError(f"Cannot use '{repo}' as a bucket name: {exc}") from None


def normalize_signup_emails(emails: Iterable[str]) -> list[str]:
    """Trimmed, lowercased, de-duplicated and validated; an invalid address refuses the whole run."""
    clean: list[str] = []
    for raw in emails:
        email = raw.strip().lower()
        if not _EMAIL.fullmatch(email):
            raise ProvisionError("--signup-email must be a plain email address (no commas, spaces or quotes).")
        if email not in clean:
            clean.append(email)
    return clean


def _plan_features(features: Iterable[str], signup_emails: list[str]) -> list[str]:
    requested = list(dict.fromkeys(f.strip() for f in features))
    unsupported = [f for f in requested if f not in PROVISIONABLE_FEATURES]
    if not requested or unsupported:
        raise ProvisionError(
            f"Cannot provision {', '.join(repr(f) for f in unsupported) or 'nothing'}; "
            f"provision supports: {', '.join(PROVISIONABLE_FEATURES)}."
        )
    if "auth" in requested and not signup_emails:
        raise ProvisionError(
            "Provisioning auth needs at least one --signup-email: sign-up is closed when the allowlist is empty (ADR 0139)."
        )
    if "auth" not in requested and signup_emails:
        raise ProvisionError("--signup-email applies only to the auth feature.")
    return [f for f in PROVISIONABLE_FEATURES if f in requested]


_URL_USERINFO = re.compile(r"(?<=://)[^/\s@]+(?=@)")
_BEARER = re.compile(r"(?i)\b(bearer|token)\s+\S+")


def _scrub(message: str, secret_values: Iterable[str]) -> str:
    """Hide known secrets, URL credentials and bearer tokens in an error from a service we called."""
    for value in secret_values:
        if value and len(value) >= _MIN_SECRET_VALUE:
            message = message.replace(value, "***")
    return _BEARER.sub(lambda m: f"{m.group(1)} ***", _URL_USERINFO.sub("***", message))[:500]


def provision_project(
    repo: str,
    features: Iterable[str],
    *,
    owner: str,
    token: str,
    signup_emails: Iterable[str] = (),
    overwrite: bool = False,
    rotate_auth_secret: bool = False,
    age_key: str | None = None,
    store: CentralConfigStore | Any | None = None,
    manifests: ProjectManifestStore | None = None,
    client: DbHostClient | Any | None = None,
    create_db: Callable[..., Any] | None = None,
    create_s3: Callable[..., Any] | None = None,
    decrypt: Callable[[str], str] | None = None,
    encrypt: Callable[[str], str] | None = None,
    new_secret: Callable[[], str] = lambda: secrets.token_urlsafe(48),
) -> ProvisionReport:
    """Provision ``features`` for the connected project ``repo`` and write ``staging.env`` conditionally."""
    repo = validate_repo_name(repo)
    emails = normalize_signup_emails(signup_emails)
    plan = _plan_features(features, emails)
    if rotate_auth_secret and "auth" not in plan:
        raise ProvisionError("--rotate-auth-secret applies only to the auth feature.")
    db_name = database_name_for(repo) if "database" in plan else ""
    bucket = bucket_name_for(repo) if "object-storage" in plan else ""

    store = store or CentralConfigStore(owner, token)
    manifests = manifests or ProjectManifestStore(store)
    if manifests.read(repo)[0] is None:
        raise ProvisionError(f"{owner}/{repo} is not connected; run 'modal-sandbox projects connect {repo}' first.")

    # Fail before creating resources when this machine cannot read and write the Staging Key file.
    staging_key, _staging_recipient = resolve_staging_age_key(age_key)
    # Read first: a file we cannot decrypt must stop us before any resource is created.
    current = read_staging_env(store, repo, age_key=staging_key, decrypt=decrypt)
    if "auth" in plan and "database" not in plan and DATABASE_URL_KEY.name not in current.values:
        raise ProvisionError(
            "auth stores its accounts in the database: provision database as well, or provision it first."
        )

    client = client or DbHostClient()
    create_db = create_db or create_database_connection
    create_s3 = create_s3 or create_s3_bucket
    known_secrets = [token, getattr(client, "admin_token", "") or ""]
    desired: dict[str, str] = {}
    outcomes: list[ResourceOutcome] = []
    try:
        project = client.ensure_project(repo)
        if not (project or {}).get("id"):
            raise ProvisionError(f"Could not resolve the Resource Plane Project for '{repo}'.")
        for feature in plan:
            if feature == "database":
                db = create_db(database_name=db_name, project_name=repo, db_host_client=client)
                known_secrets.append(db.password)
                desired[DATABASE_URL_KEY.name] = rewrite_sslrootcert(db.connection_string, "ca.crt")
                outcomes.append(ResourceOutcome(feature, "database", db.name, not db.already_existed))
            elif feature == "object-storage":
                s3 = create_s3(bucket_name=bucket, project_name=repo, db_host_client=client)
                known_secrets.append(s3.secret_access_key)
                desired.update(s3_env_vars(s3))
                outcomes.append(ResourceOutcome(feature, "bucket", s3.bucket_name, not s3.already_existed))
            else:
                desired[ALLOWLIST_KEY] = ",".join(emails)
                if rotate_auth_secret or AUTH_SECRET_KEY not in current.values:
                    desired[AUTH_SECRET_KEY] = new_secret()
                    known_secrets.append(desired[AUTH_SECRET_KEY])
    except ProvisionError:
        raise
    except Exception as exc:  # noqa: BLE001 - HTTP and MCP errors may echo request or response content
        raise ProvisionError(
            f"Resource Plane step failed ({type(exc).__name__}): {_scrub(str(exc), known_secrets)}. "
            "Resources already created are reused when you run it again."
        ) from None

    overwrite_keys = frozenset(k for k in desired if overwrite and k != AUTH_SECRET_KEY)
    if rotate_auth_secret:
        overwrite_keys |= {AUTH_SECRET_KEY}
    merge = merge_staging_values(current.values, desired, overwrite=overwrite_keys)
    if merge.changed:
        try:
            write_staging_env(store, repo, merge.values, expected_sha=current.sha,
                              age_key=staging_key, encrypt=encrypt)
        except StagingEnvError as exc:
            raise ProvisionError(
                f"{exc} The resources exist; running provision again is safe and writes {STAGING_ENV_NAME}."
            ) from None
    return ProvisionReport(repo, repo, tuple(outcomes), merge, merge.changed)
