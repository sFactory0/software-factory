"""The Factory Host and Resource Plane credentials, declared once for the doctor, AGENTS.md and drift tests.

Factory Host SSH settings use ``FACTORY_HOST_SSH_*``; old ``RESOURCE_PLANE_SSH_*`` and
``DEPLOYMENT_HOST_SSH_*`` names remain compatibility aliases. Every credential is shown as a name and a
state, never as a value (ADR 0143, ADR 0148).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from sandbox import host_ssh

Check = Literal["presence", "host-key", "domain", "admin-token"]


@dataclass(frozen=True)
class Credential:
    """One entry of the map: the names it reads, where it lives, and who may hold it."""

    group: str
    purpose: str
    location: str
    holders: str
    names: tuple[str, ...] = ()
    label: str = ""
    # The first name is the documented name; the rest are accepted fallbacks.
    check: Check = "presence"
    default: str = ""
    note: str = ""
    problem_when_missing: bool = False

    def __post_init__(self) -> None:
        if not self.label:
            object.__setattr__(
                self,
                "label",
                self.names[0] if self.names else "Factory Host SSH host key",
            )


GROUPS = (
    "Factory Host SSH",
    "Dashboard and deployment",
    "Resource Plane",
    "Host-held runtime credentials",
)

CREDENTIALS: tuple[Credential, ...] = (
    Credential(
        group=GROUPS[0],
        names=host_ssh.names(host_ssh.HOST),
        purpose="Hostname or IP that `modal-sandbox infra` and `deploy-app` SSH to.",
        location="Factory-root `.env` for bootstrap; after activation, the Factory Host connection in Factory Settings.",
        holders="Factory Host and factory-repository Development Sandboxes. Never a project sandbox.",
        problem_when_missing=True,
    ),
    Credential(
        group=GROUPS[0],
        names=host_ssh.names(host_ssh.USER),
        purpose="SSH user for Factory Host commands.",
        location="Factory-root `.env` for bootstrap; after activation, the Factory Host connection in Factory Settings. Defaults to `root`.",
        holders="Factory Host and factory-repository Development Sandboxes. Never a project sandbox.",
        default="root",
    ),
    Credential(
        group=GROUPS[0],
        names=host_ssh.names(host_ssh.PORT),
        purpose="SSH port for Factory Host commands.",
        location="Factory-root `.env` for bootstrap; after activation, the Factory Host connection in Factory Settings. Defaults to `22`.",
        holders="Factory Host and factory-repository Development Sandboxes. Never a project sandbox.",
        default="22",
    ),
    Credential(
        group=GROUPS[0],
        names=(
            host_ssh.KEY,
            host_ssh.PRIVATE_KEY,
            "DEPLOYMENT_HOST_SSH_KEY",
            "RESOURCE_PLANE_SSH_KEY",
            "RESOURCE_PLANE_SSH_PRIVATE_KEY",
        ),
        purpose="Path to the Factory Host SSH private key; `FACTORY_HOST_SSH_PRIVATE_KEY` is the resolved key "
        "material deployment commands read.",
        location="Factory-root `.env` for the bootstrap path, normally `.secrets/resource_plane_ssh`; after activation, "
        "the write-only Factory Host connection in Factory Settings.",
        holders="The Factory Backend, Factory Host deployment commands and factory-repository Development Sandboxes. Never a project sandbox.",
        problem_when_missing=True,
    ),
    Credential(
        group=GROUPS[0],
        label="Factory Host SSH host key",
        purpose="Public host key checked strictly on every SSH command; pin it once on the CLI or confirm it when activating the Factory Host connection.",
        location="Factory Config Store at `factory-host/known_hosts` on the Factory Host, or the Factory Host connection in Factory Settings; copied to "
        "`~/.config/software-factory/known_hosts` and delivered to factory-repository sandboxes.",
        holders="Public key only; the Factory Host and factory-repository Development Sandboxes that run SSH commands to it.",
        check="host-key",
    ),
    Credential(
        group=GROUPS[1],
        names=("WEB_UI_USERNAME",),
        purpose="Shared Basic-auth user for the Factory Dashboard, Factory Backend and Resources Dashboard.",
        location="Factory-root `.env`; `/opt/*/.env` on the Factory Host; the Vercel dashboard project's Production "
        "target.",
        holders="Factory Host and the Vercel Production target only. Never a Development Sandbox or a project's deployed "
        "runtime; a sandbox receives a repository-scoped Factory API credential instead.",
    ),
    Credential(
        group=GROUPS[1],
        names=("WEB_UI_PASSWORD",),
        purpose="Shared Basic-auth password for the Factory Dashboard, Factory Backend and Resources Dashboard.",
        location="Factory-root `.env`; `/opt/*/.env` on the Factory Host; the Vercel dashboard project's Production "
        "target (encrypted).",
        holders="Factory Host and the Vercel Production target only. Never a Development Sandbox or a project's deployed "
        "runtime; a sandbox receives a repository-scoped Factory API credential instead.",
    ),
    Credential(
        group=GROUPS[1],
        names=("STAGING_WEB_UI_USERNAME",),
        purpose="Basic-auth user for the Preview Factory (the staging stack); Deploy Preview Factory requires it and never falls back to `WEB_UI_USERNAME`.",
        location="Factory-root `.env`; copied into `/opt/factory-staging/.env` on the Factory Host; the Vercel dashboard project's Preview target. Preview-only values; the Factory Host keeps a copy in `/opt/factory-preview/web-ui.env` (mode 600).",
        holders="Factory Host and the Vercel Preview target. Never a project's deployed runtime.",
        note="optional; staging-specific override",
    ),
    Credential(
        group=GROUPS[1],
        names=("STAGING_WEB_UI_PASSWORD",),
        purpose="Basic-auth password for the Preview Factory (the staging stack); Deploy Preview Factory requires it and never falls back to `WEB_UI_PASSWORD`.",
        location="Factory-root `.env`; copied into `/opt/factory-staging/.env` on the Factory Host; the Vercel dashboard project's Preview target. Preview-only values; the Factory Host keeps a copy in `/opt/factory-preview/web-ui.env` (mode 600).",
        holders="Factory Host and the Vercel Preview target. Never a project's deployed runtime.",
        note="optional; staging-specific override",
    ),
    Credential(
        group=GROUPS[1],
        names=("APPS_BASE_DOMAIN",),
        purpose="Root DNS domain for `https://<domain>` and the `docs.`, `resources.` and hosted-app subdomains.",
        location="Factory-root `.env`.",
        holders="Factory Host. Not a secret.",
    ),
    Credential(
        group=GROUPS[1],
        names=("FACTORY_PUBLIC_URL",),
        purpose="Optional public origin another device uses to reach the Factory Backend for Trusted Device access; "
        "defaults to `https://APPS_BASE_DOMAIN`.",
        location="Factory-root `.env`; the Staging Factory Compose file sets `https://staging.<APPS_BASE_DOMAIN>`.",
        holders="Factory Host. Not a secret.",
        note="optional; Trusted Device delivery override",
    ),
    Credential(
        group=GROUPS[1],
        names=("GH_TOKEN", "GITHUB_TOKEN"),
        purpose="GitHub access for deployment commands using the contributor/fork Source Deployment Mode (building images, "
        "source checkout and workflow dispatch). Runtime Repository Catalog, Issues, clones and automation access uses "
        "the Factory's GitHub Organization Connection, never a broad PAT; Consumer Deployment Mode requires no token.",
        location="Factory-root `.env` only for Source Deployment Mode; not a Host Configuration key and not required in "
        "Consumer Deployment Mode.",
        holders="Factory Host deployment commands using Source Deployment Mode. Never a sandbox "
        "or project runtime.",
        problem_when_missing=False,
    ),
    Credential(
        group=GROUPS[1],
        names=("GH_ORG_NAME",),
        purpose="Default GitHub organization for Source Deployment Mode and contributor shorthand repository names. "
        "A Factory Host's runtime organization comes from its GitHub Organization Connection.",
        location="Factory-root `.env` for Source Deployment Mode and contributor CLI use; not a Host Configuration key.",
        holders="Factory Host deployment commands and the contributor CLI. Not a secret and never a "
        "sandbox launch variable.",
        problem_when_missing=False,
    ),
    Credential(
        group=GROUPS[1],
        names=("GHCR_TOKEN", "GH_TOKEN"),
        label="GHCR_TOKEN",
        purpose="Optional GitHub Container Registry token for private images in Source Deployment Mode; `GH_TOKEN` is "
        "the fallback. Consumer Deployment Mode and Official Releases pull only anonymously accessible digest-pinned "
        "images and need no registry credential. `GHCR_USERNAME` names the registry user.",
        location="Factory-root `.env`; used by Source Deployment Mode deployments for image pulls.",
        holders="Factory Host deployment commands using Source Deployment Mode. Never a sandbox.",
        note="optional; falls back to GH_TOKEN",
    ),
    Credential(
        group=GROUPS[1],
        names=("GHCR_USERNAME",),
        purpose="Optional GitHub Container Registry user for private image pulls in Source Deployment Mode.",
        location="Factory-root `.env`; used with `GHCR_TOKEN` or `GH_TOKEN` by Source Deployment Mode deployments.",
        holders="Factory Host deployment commands using Source Deployment Mode. Never a sandbox. "
        "Consumer Deployment Mode needs no registry login.",
        note="optional; defaults to `x-access-token`",
    ),
    Credential(
        group=GROUPS[1],
        names=("DOCKERHUB_OWNER",),
        purpose="Docker Hub namespace that holds the Development Sandbox Environment Image "
        "(`docker.io/<namespace>/software-factory-environment`); defaults to the public official namespace "
        "`youngmahesh`. Consumer Deployment Mode uses the release manifest's pinned repository.",
        location="Factory-root `.env` for Source Deployment Mode; not a Host Configuration key.",
        holders="Factory Host deployment commands and Development Sandbox launch resolution. Not a secret.",
        note="optional; defaults to `youngmahesh`",
    ),
    Credential(
        group=GROUPS[1],
        names=("CLOUDFLARE_DNS_API_TOKEN", "CLOUDFLARE_API_TOKEN"),
        label="CLOUDFLARE_DNS_API_TOKEN",
        purpose="DNS-01 token for the wildcard TLS certificate; `CLOUDFLARE_API_TOKEN` is the fallback.",
        location="Factory-root `.env`; written to `/opt/caddy/.env` on the Factory Host.",
        holders="Factory Host. Never a sandbox.",
        note="needed for wildcard TLS",
    ),
    Credential(
        group=GROUPS[1],
        names=("FACTORY_DEPLOYMENT_CHANNEL",),
        purpose="Deployment mode: `official-release` selects the Consumer Deployment Mode that installs verified "
        "Official Release manifests, digest-pinned anonymous GHCR images and the checksummed source archive. `source` "
        "is the default contributor/fork deployment path that builds images and reads GitHub with deployment tokens.",
        location="Factory-root `.env` or the Factory Host environment.",
        holders="Factory Host deployment commands. Not a secret.",
        note="optional; defaults to `source`",
    ),
    Credential(
        group=GROUPS[1],
        names=("FACTORY_RELEASE_MANIFEST_URL",),
        label="FACTORY_RELEASE_MANIFEST_URL",
        purpose="Optional Official Release manifest URL override (for example a mirror or pinned release) used by "
        "Consumer Deployment Mode and `modal-sandbox onboard`.",
        location="Factory-root `.env` or the onboarding process environment.",
        holders="Factory Host deployment commands and fresh-host onboarding. Never a credential.",
        note="optional; Consumer Deployment Mode only",
    ),
    Credential(
        group=GROUPS[1],
        names=("FACTORY_RELEASE_CACHE_DIR",),
        label="FACTORY_RELEASE_CACHE_DIR",
        purpose="Optional local directory for the verified Official Release manifest, checksummed source archive and "
        "applied-release marker used by Consumer Deployment Mode and `modal-sandbox onboard`; holds no credential.",
        location="Factory-root `.env` or the onboarding process environment; defaults to `<FACTORY_DATA_DIR>/release-cache`.",
        holders="Factory Host deployment commands and fresh-host onboarding. Never a credential.",
        note="optional; Consumer Deployment Mode only",
    ),
    Credential(
        group=GROUPS[1],
        names=("CLOUDFLARE_ACCOUNT_ID",),
        purpose="Cloudflare account ID for the landing page and the temporary Factory Docs Cloudflare Pages rollback.",
        location="Factory-root `.env`.",
        holders="Factory Host. Never a sandbox.",
        note="optional; not needed for Vercel documentation publishing",
    ),
    Credential(
        group=GROUPS[1],
        names=("CLOUDFLARE_API_TOKEN",),
        purpose="Cloudflare API token for the landing page, DNS fallback, and temporary Factory Docs Cloudflare Pages rollback.",
        location="Factory-root `.env`.",
        holders="Factory Host. Never a sandbox.",
        note="optional; not needed for Vercel documentation publishing",
    ),
    Credential(
        group=GROUPS[2],
        names=("RESOURCE_PLANE_DOMAIN", "RESOURCE_PLANE_URL", "DB_HOST_URL"),
        label="RESOURCE_PLANE_DOMAIN",
        purpose="Resource Plane API hostname; derived from `APPS_BASE_DOMAIN` when unset.",
        location="Factory-root `.env`; Host Configuration key `resource_plane_domain` on a Factory Host.",
        holders="Factory Host and Development Sandboxes. Not a secret.",
        check="domain",
        problem_when_missing=True,
    ),
    Credential(
        group=GROUPS[2],
        names=("RESOURCE_PLANE_ADMIN_TOKEN", "RESOURCE_PLANE_TOKEN", "DB_HOST_TOKEN"),
        label="RESOURCE_PLANE_ADMIN_TOKEN",
        purpose="Bearer token for Resource Plane administration (`create-db`, `create-s3`).",
        location="Host Configuration key `resource_plane_admin_token`; an existing `.env` value seeds it once. "
        "The other names are retired aliases the doctor still recognises.",
        holders="Factory Host and factory-repository Development Sandboxes only. Never a project sandbox.",
        check="admin-token",
        problem_when_missing=True,
    ),
    Credential(
        group=GROUPS[3],
        names=("AGE_PRIVATE_KEY", "SOPS_AGE_KEY"),
        label="AGE_PRIVATE_KEY",
        purpose="Configuration-store decryption key for repository environment files.",
        location="Host Configuration key `age_private_key`; an existing `.env` value seeds it once.",
        holders="Factory Host and factory-repository Development Sandboxes only. Never a project sandbox.",
        note="optional; needed to read repository environments",
    ),
    Credential(
        group=GROUPS[3],
        names=("AGE_RECIPIENT",),
        purpose="Public recipient of the configuration-store key; `push-repo-env` encrypts to it. Not a secret.",
        location="Derived at launch from Host Configuration key `age_private_key`; a value under this name in `.env` or the environment is never delivered.",
        holders="Every Development Sandbox. The public half only.",
        note="optional; set in a sandbox only when a configuration-store key exists",
    ),
    Credential(
        group=GROUPS[3],
        names=("STAGING_AGE_PRIVATE_KEY",),
        purpose="Staging Key that decrypts `staging.env`.",
        location="Host Configuration key `staging_age_private_key`; delivered only to factory-repository "
        "sandboxes.",
        holders="Factory Host and factory-repository Development Sandboxes only. Never a project sandbox.",
        note="needed for staging deploys",
    ),
    Credential(
        group=GROUPS[3],
        names=("MODAL_TOKENS",),
        purpose="JSON list of Modal Profiles for Development Sandbox launches and `--modal`.",
        location="Host Configuration Modal Profiles on a Factory Host; `~/.modal.toml` or this variable locally.",
        holders="Factory Host and Development Sandboxes launched with `--modal`; a local launch may use a local Modal Profile. No other launch receives it.",
        note="optional; a saved Modal Profile or ~/.modal.toml also works",
    ),
    Credential(
        group=GROUPS[3],
        names=("EXA_API_KEY",),
        purpose="Native Exa web search in OpenCode.",
        location="Host Configuration key `exa_api_key`; an existing `.env` value seeds it once.",
        holders="Factory Host and Development Sandboxes. Never a project's deployed runtime.",
        note="optional; dashboard-managed under Settings > Connections > OpenCode",
    ),
    Credential(
        group=GROUPS[3],
        names=("CONTEXT7_API_KEY",),
        purpose="Context7 MCP documentation lookups in OpenCode.",
        location="Host Configuration key `context7_api_key`; an existing `.env` value seeds it once.",
        holders="Factory Host and Development Sandboxes. Never a project's deployed runtime.",
        note="optional; dashboard-managed under Settings > Connections > OpenCode",
    ),
    Credential(
        group=GROUPS[3],
        names=("DOCKER_ID", "DOCKER_PAT"),
        purpose="Optional local fallback for Docker Cloud Sandboxes. The Factory Host uses Sign in with Docker instead.",
        location="Local `.env` only. On a Factory Host the Docker Connection is a write-only OAuth session in Factory Settings > Connections; the PAT is exchanged and never stored.",
        holders="Local fallback only. The Factory Host holds the OAuth session; no Development Sandbox receives either value.",
        note="optional; Sign in with Docker in Settings > Connections is preferred",
    ),
    Credential(
        group=GROUPS[3],
        label="GitHub Organization Connection",
        purpose="One GitHub App and organization per Factory for short-lived, repository-scoped runtime installation "
        "tokens and Development Sandbox Launch Capabilities. The App Manifest flow or existing App credentials save "
        "the App ID, installation ID, and private key; no PAT fallback remains once an App is connected.",
        location="Host Configuration keys `github_app_id`, `github_app_installation_id`, and the write-only credential "
        "`github_app_private_key`; connection metadata and one-time setup flows live in `factory.db`.",
        holders="Factory Host only; the private key never reaches a Development Sandbox, Trusted Device bundle, "
        "dashboard response or log. Development Sandboxes receive only a one-repository Launch Capability, which Git and `gh` exchange for write access to that repository's contents, workflow files, issues, and pull requests and for manual workflow dispatch; repository workflows run only by manual dispatch (`workflow_dispatch`) with no automatic or scheduled trigger (ADR 0179). Installed Trusted "
        "Devices fetch short-lived installation tokens with their bound client token.",
        note="replaces the retired runtime `GH_TOKEN` and `GH_ORG_NAME` Host Configuration keys",
    ),
    Credential(
        group=GROUPS[3],
        names=("CLOUDFLARE_TUNNEL_TOKEN",),
        purpose="Token for the preconfigured sandbox application tunnel.",
        location="Host Configuration key `tunnel_token`; an existing `.env` value seeds it once.",
        holders="Factory Host and Development Sandboxes whose launch enables the tunnel (not `--no-cloudflare`).",
        note="optional; delivered only to launches that enable the tunnel; without a token startup skips the tunnel",
    ),
    Credential(
        group=GROUPS[3],
        names=("SECRETS_STORE_URL",),
        purpose="Address of the Secrets Store API the Factory Backend calls; defaults to `http://172.24.0.1:8790`.",
        location="The Factory Backend's environment on the Factory Host; the Store API's environment file.",
        holders="The Factory Host only. Not a secret.",
        note="optional; set at the Secrets Store cutover",
    ),
    Credential(
        group=GROUPS[3],
        names=("SECRETS_STORE_TOKEN",),
        purpose="Bearer token the Factory Backend presents to the Secrets Store API; it never reaches a sandbox.",
        location="The Factory Backend's environment on the Factory Host; the Store API's environment file.",
        holders="The Factory Host only.",
        note="needed after the Secrets Store cutover",
    ),
    Credential(
        group=GROUPS[3],
        names=("SECRETS_STORE_ENABLED",),
        purpose="Cutover flag that makes the Factory Backend read and write repository env records in the Secrets Store.",
        location="The Factory Backend's environment on the Factory Host.",
        holders="The Factory Host only. Not a secret.",
        note="optional; set last at the Secrets Store cutover",
    ),
)

# Deployment configuration that is not a credential: coordinates, paths and public settings. Keeping the list here
# lets the drift test fail when a new deployment key appears without being classified (ADR 0148).
NON_CREDENTIAL_DEPLOYMENT_KEYS = frozenset(
    {
        "CADDY_STORE_PROFILE",
        "CLOUDFLARE_PAGES_BRANCH",
        "CLOUDFLARE_PAGES_PROJECT",
        "FACTORY_DASHBOARD_VERCEL_PROJECT_ID",
        "FACTORY_DOCS_VERCEL_PROJECT_ID",
        "FACTORY_DEPLOYMENT_CHANNEL",
        "FACTORY_RELEASE_CACHE_DIR",
        "FACTORY_RELEASE_MANIFEST_URL",
        "FACTORY_HOST_KNOWN_HOSTS",
        "FACTORY_HOST_SERVICE_ROOT",
        "FACTORY_HOST_SERVICE_BIND_ADDRESS",
        "FACTORY_HOST_SERVICE_LIVE_PORT",
        "FACTORY_HOST_SERVICE_STAGING_PORT",
        "FACTORY_STAGING_BACKEND_UPSTREAM",
        "GHCR_OWNER",
        "GHCR_REPO",
        "SANDBOX_DASHBOARD_UPSTREAM",
    }
)


def credential_names() -> frozenset[str]:
    """Every environment name mentioned by the map, aliases included."""
    return frozenset(name for credential in CREDENTIALS for name in credential.names)


def _display_names(credential: Credential) -> str:
    if not credential.names:
        return credential.label
    first, *fallbacks = credential.names
    text = f"`{first}`"
    if fallbacks:
        text += " (fallback " + ", ".join(f"`{name}`" for name in fallbacks) + ")"
    return text


def _cell(text: str) -> str:
    return text.replace("|", "\\|")


def render_credentials_map() -> str:
    """The AGENTS.md map: one table per group, with purpose, location and who may hold it."""
    lines: list[str] = []
    for group in GROUPS:
        rows = [credential for credential in CREDENTIALS if credential.group == group]
        lines.extend(
            [
                f"### {group}",
                "",
                "| Credential | Purpose | Lives in | Who may hold it |",
                "| :--- | :--- | :--- | :--- |",
            ]
        )
        for credential in rows:
            lines.append(
                f"| {_display_names(credential)} | {_cell(credential.purpose)} | {_cell(credential.location)} | "
                f"{_cell(credential.holders)} |"
            )
        lines.append("")
    return "\n".join(lines).rstrip()
