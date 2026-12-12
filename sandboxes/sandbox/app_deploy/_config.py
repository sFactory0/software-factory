"""Configuration, target resolution, domain naming, and env synthesis for deploy-app."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path, PurePosixPath
import re
import urllib.parse

from sandbox.caddy_wildcard import (
    normalize_base_domain,
    sanitize_app_slug,
    validate_subdomain_label,
)

RESERVED_APP_SUBDOMAINS: frozenset[str] = frozenset({"deploy", "docs", "resources"})
GITHUB_REMOTE_RE = re.compile(r"github\.com[:/]([^/]+)/([^/\s]+?)(?:\.git)?$")


@dataclass
class AppDeployRequest:
    """Options controlling host-only deployment of a Hosted App to the VPS."""

    target: str | None = None  # Used only as the app name by teardown.
    repo: str | None = None
    branch: str = "main"
    commit: str | None = None  # Deploy exactly this commit instead of resolving the branch head.
    subdomain: str | None = None
    base_domain: str | None = None
    cf_dns_token: str | None = None
    skip_migrate: bool = False
    build_on_host: bool = False
    sync_caddy_store: bool = False
    profile: str | None = None
    host: str | None = None
    user: str | None = None
    port: int | None = None
    key_path: str | Path | None = None
    remote_base_dir: str = "/root"

    def __post_init__(self) -> None:
        if self.commit is not None:
            clean = self.commit.strip().lower()
            if not re.fullmatch(r"[0-9a-f]{40}", clean):
                raise ValueError("A Hosted App commit must be a full 40-character commit SHA.")
            self.commit = clean


@dataclass
class AppDeployResult:
    """Summary returned after deploying a Hosted App to the VPS."""

    repo_name: str
    app_slug: str
    remote_dir: str
    domain: str
    url: str
    container_name: str
    source_mode: str
    migrated: bool
    image_digest: str | None = None
    commit: str | None = None


@dataclass
class AppTeardownResult:
    """Summary returned after tearing down a Hosted App from the VPS."""

    repo_name: str
    app_slug: str
    remote_dir: str
    purged: bool
    message: str


@dataclass
class DeployTarget:
    """Resolved GitHub repository deployment target."""

    bare_repo: str
    app_slug: str
    org_name: str | None = None

    def __post_init__(self) -> None:
        for label, value in (("repository", self.bare_repo), ("owner", self.org_name)):
            if value is not None and (
                not re.fullmatch(r"[A-Za-z0-9_.-]+", value) or value in {".", ".."}
            ):
                raise ValueError(f"Invalid Hosted App {label}: {value!r}")

    def remote_directory(self, base_dir: str) -> str:
        base = PurePosixPath(base_dir)
        if not base.is_absolute() or ".." in base.parts or any(char in base_dir for char in ("'", "\n", "\r", "\0")):
            raise ValueError("Hosted App remote base directory must be an absolute, unambiguous path.")
        return (base / self.bare_repo).as_posix()


def _parse_repo_spec(repo: str, default_org: str | None) -> tuple[str | None, str]:
    clean = repo.strip().rstrip("/")
    if "/" in clean:
        owner, bare = clean.split("/", 1)
        return owner.strip(), bare.strip()
    return (default_org.strip() if default_org else None), clean


def resolve_deploy_target(
    target: str | None = None,
    repo: str | None = None,
    *,
    cwd: Path | None = None,
    default_org: str | None = None,
) -> DeployTarget:
    """Resolves a GitHub repository, retaining a name-only target for teardown."""
    work_dir = (cwd or Path.cwd()).resolve()

    if target and target.strip():
        raw_target = target.strip()
        cand = Path(raw_target).expanduser()
        if not cand.is_absolute():
            cand = (work_dir / cand).resolve()
        if cand.is_dir() or raw_target.startswith((".", "/", "~")):
            raise ValueError("deploy-app deploys from GitHub only; pass --repo <name> [--branch <branch>].")

        org, bare = _parse_repo_spec(repo or raw_target, default_org)
        return DeployTarget(
            bare_repo=bare,
            app_slug=sanitize_app_slug(bare),
            org_name=org,
        )

    if repo and repo.strip():
        org, bare = _parse_repo_spec(repo, default_org)
        return DeployTarget(
            bare_repo=bare,
            app_slug=sanitize_app_slug(bare),
            org_name=org,
        )

    raise ValueError("Pass --repo <name> [--branch <branch>] to deploy a GitHub repository.")


def resolve_app_domain(
    app_slug: str,
    base_domain: str,
    subdomain: str | None = None,
) -> tuple[str, str]:
    """Resolves (subdomain_label, fqdn) for a Hosted App under the App Base Domain."""
    clean_base = normalize_base_domain(base_domain)
    if subdomain and subdomain.strip():
        raw_sub = subdomain.strip().lower()
        suffix = f".{clean_base}"
        if raw_sub.endswith(suffix):
            raw_sub = raw_sub[: -len(suffix)]
        label = validate_subdomain_label(raw_sub)
    else:
        label = validate_subdomain_label(sanitize_app_slug(app_slug))
    if label in RESERVED_APP_SUBDOMAINS:
        raise ValueError(
            f"Subdomain '{label}' is reserved under App Base Domain ({clean_base}). "
            "Pass --subdomain to choose another subdomain."
        )
    return label, f"{label}.{clean_base}"


def rewrite_sslrootcert(database_url: str, cert_path: str = "/app/.certs/ca.crt") -> str:
    """Normalizes sslrootcert in DATABASE_URL so containerized apps resolve staged certs."""
    raw = database_url.strip()
    if not raw or "ssl" not in raw.lower():
        return raw
    try:
        parsed = urllib.parse.urlsplit(raw)
        params = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
    except ValueError:
        return raw

    has_cert = any(k == "sslrootcert" for k, _ in params)
    has_verify = any(k == "sslmode" and v == "verify-full" for k, v in params)
    if not has_cert and not has_verify:
        return raw

    updated_params: list[tuple[str, str]] = []
    replaced = False
    for k, v in params:
        if k == "sslrootcert":
            updated_params.append((k, cert_path))
            replaced = True
        else:
            updated_params.append((k, v))
    if not replaced:
        updated_params.append(("sslrootcert", cert_path))

    return urllib.parse.urlunsplit(
        (parsed.scheme, parsed.netloc, parsed.path, urllib.parse.urlencode(updated_params), parsed.fragment)
    )


def build_remote_app_env(
    base_env: dict[str, str],
    *,
    fqdn: str,
    container_name: str,
) -> dict[str, str]:
    """Produces production runtime/build env vars for the remote Hosted App."""
    merged = dict(base_env)
    app_url = f"https://{fqdn}"
    merged["NODE_ENV"] = "production"
    merged["NEXT_PUBLIC_APP_URL"] = app_url
    merged["EXPO_PUBLIC_API_URL"] = app_url
    merged["APP_CONTAINER_NAME"] = container_name
    merged["RESOURCE_PLANE_CA_CERT"] = "/app/.certs/ca.crt"
    if merged.get("DATABASE_URL"):
        merged["DATABASE_URL"] = rewrite_sslrootcert(merged["DATABASE_URL"])
    return merged


def serialize_dotenv(env_dict: dict[str, str]) -> str:
    """Serializes environment mappings cleanly into UTF-8 .env text."""
    lines: list[str] = []
    for key, val in env_dict.items():
        if val == "" or any(ch in val for ch in (" ", "\t", "\n", "#", "'", '"', "$")):
            escaped = val.replace("\\", "\\\\").replace('"', '\\"')
            lines.append(f'{key}="{escaped}"')
        else:
            lines.append(f"{key}={val}")
    return "\n".join(lines) + ("\n" if lines else "")
