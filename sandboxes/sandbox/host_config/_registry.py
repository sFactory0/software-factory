"""The keys of the Host Configuration: what each holds, whether it is secret, and where it is seeded from."""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

from . import _validators as validators
from . import _connection_validators as connection_validators
from ._github_app_verify import verify_github_app_private_key
from ._github_verify import verify_github_token
from ._pool_prefix import DEFAULT_PREFIXES, prefix_guard
from sandbox.provenance import is_factory_repository

FACTORY_REPOSITORY_SANDBOX_ENV = "FACTORY_REPOSITORY_SANDBOX"


def _tracked_ssh_public_key() -> str | None:
    from shared.image import load_ssh_pub_key

    try:
        return load_ssh_pub_key()
    except OSError:
        return None


def derived_resource_plane_domain() -> str | None:
    """``resources.<APPS_BASE_DOMAIN>`` from the bootstrap environment, or ``None`` without an App Base Domain."""
    from sandbox.caddy_wildcard._rendering import resolve_default_resource_plane_domain

    return resolve_default_resource_plane_domain()


@dataclass(frozen=True)
class Key:
    name: str
    label: str
    type: Literal[
        "volume-prefix", "text", "email", "timezone", "domain", "ssh-public-key", "github-org", "github-token",
        "github-app-id", "github-app-installation", "github-app-private-key",
        "tunnel-token", "age-private-key", "resource-plane-token", "resource-plane-domain",
        "factory-host-connection", "cpu-count", "memory-gib", "sandbox-size",
    ] = "text"
    secret: bool = False
    # Environment variables imported once, in order, on the first read with no stored value.
    seed_env: tuple[str, ...] = ()
    # The variable a launch injects the resolved value as (None when the value is not launch input).
    launch_env: str | None = None
    # Used when nothing is stored; a callable lets the tracked-file fallback be read lazily.
    default: str | Callable[[], str | None] | None = None
    # What consumers fall back to when nothing is stored, without it being stored or launched: an environment
    # value equal to it is not imported as an override (the value only matters once it differs).
    derived: Callable[[], str | None] | None = None
    validate: Callable[[str], str] = validators.text
    # Checks a value against its service before it is stored; raises Rejected or Unavailable.
    verify: Callable[[str], None] | None = None
    # Whether a Settings Export includes it. Secrets are never exportable.
    exportable: bool = True
    # Where the dashboard edits it: "general" is Host defaults under Settings; "providers" is Providers (Advanced).
    section: Literal["general", "connections", "providers"] = "general"
    # The backend creates the value on first use and no one can enter or remove it (a status secret). Always secret.
    generated: bool = False
    # Called with (current effective value, new value) before a change is stored; raises Rejected or Unavailable.
    guard: Callable[[str | None, str], None] | None = None
    # A non-secret value derived from a saved secret for display (for example an age public key).
    public_value: Callable[[str], str] | None = None
    # Owned by a dedicated Dashboard panel rather than the generic field: absent from view_all, not saved by key.
    hidden: bool = False
    managed: bool = False
    # Overlaid on a Factory Host by the Connection readers: the launch variable takes the stored value, or is removed.
    connection: bool = False
    # A launch variable with a scope is delivered only when its launch context matches.
    launch_scope: Literal["factory-repository"] | None = None
    # The sandbox type whose launches this resource limit sets (Host Defaults → Sandbox resources); None otherwise.
    sandbox_type: str | None = None
    # The (value, label) pairs a "sandbox-size" key accepts, in the order the dashboard lists them.
    choices: tuple[tuple[str, str], ...] = ()

    def __post_init__(self) -> None:
        if self.generated and not self.secret:
            object.__setattr__(self, "secret", True)
        if self.secret and self.exportable:
            object.__setattr__(self, "exportable", False)

    def default_value(self) -> str | None:
        return self.default() if callable(self.default) else self.default


def launch_scope_allows(
    key: Key,
    target_repository: str | None,
    factory_repository: str | None = None,
) -> bool:
    """Interpret a registered launch scope against the fully qualified target repository identity."""
    if key.launch_scope is None:
        return True
    if key.launch_scope != "factory-repository":
        return False
    return is_factory_repository(target_repository, factory_repository)


def factory_repository_launch_signal(
    target_repository: str | None, factory_repository: str | None = None
) -> dict[str, str | None]:
    """Mark a sandbox only when a declared factory-repository launch scope applies to its target."""
    is_factory = any(
        key.launch_scope == "factory-repository"
        and launch_scope_allows(key, target_repository, factory_repository)
        for key in REGISTRY.keys
    )
    return {FACTORY_REPOSITORY_SANDBOX_ENV: "1"} if is_factory else {}


@dataclass(frozen=True)
class Registry:
    keys: tuple[Key, ...] = field(default_factory=tuple)

    def get(self, name: str) -> Key:
        for key in self.keys:
            if key.name == name:
                return key
        raise KeyError(name)

    def settings(self) -> tuple[Key, ...]:
        return tuple(key for key in self.keys if not key.secret)

    def credentials(self) -> tuple[Key, ...]:
        return tuple(key for key in self.keys if key.secret)


def _require_unique(kind: str, values) -> None:
    seen: set[str] = set()
    for value in values:
        if value in seen:
            raise ValueError(f"{kind} {value!r} is declared more than once")
        seen.add(value)


def validate_registry(registry: Registry) -> Registry:
    """Refuse a registry whose rows contradict each other or refer to a key that is not registered (ADR 0148, decision 3)."""
    names = [key.name for key in registry.keys]
    _require_unique("host configuration key", names)
    for key in registry.keys:
        if not key.name or not key.label:
            raise ValueError(f"host configuration key {key.name!r} needs a name and a label")
        if key.connection and not key.launch_env:
            raise ValueError(f"connection {key.name!r} needs a launch variable")
        if key.type == "age-private-key" and key.public_value is None:
            raise ValueError(f"age private key {key.name!r} needs a public-value derivation")
    _require_unique("launch variable", [key.launch_env for key in registry.keys if key.launch_env])
    _require_unique("seed variable", [variable for key in registry.keys for variable in key.seed_env])
    # The Sign-in Pool readers (_pools) name these keys by provider.
    for provider in DEFAULT_PREFIXES:
        for suffix in ("pool_prefix", "status_secret"):
            reference = f"{provider}_{suffix}"
            if reference not in names:
                raise ValueError(f"the {provider} Sign-in Pool refers to {reference!r}, which is not registered")
    return registry


# Docker Cloud's supported CPU and memory pairs: (size name, CPUs, memory in MiB), as its compute sizes table lists them.
DOCKER_CLOUD_SIZES: tuple[tuple[str, int, int], ...] = (
    ("micro", 1, 2048), ("small", 2, 4096), ("medium", 4, 8192), ("large", 8, 16384), ("xl", 16, 32768),
)

REGISTRY = validate_registry(Registry((
    Key("git_name", "Git name", type="text", seed_env=("DEFAULT_GIT_NAME",), launch_env="DEFAULT_GIT_NAME", validate=validators.person_name),
    Key("git_email", "Git email", type="email", seed_env=("DEFAULT_GIT_EMAIL",), launch_env="DEFAULT_GIT_EMAIL", validate=validators.email),
    # No maintainer default: the dashboard proposes the browser's timezone until one is saved.
    Key("timezone", "Timezone", type="timezone", seed_env=("DEFAULT_TIMEZONE",), launch_env="DEFAULT_TIMEZONE", validate=validators.timezone),
    Key("tunnel_domain", "Tunnel domain", type="domain", seed_env=("MODAL_SANDBOX_TUNNEL_DOMAIN", "CLOUDFLARE_TUNNEL_DOMAIN"), launch_env="MODAL_SANDBOX_TUNNEL_DOMAIN", validate=validators.domain),
    # Sign-in Pool prefixes (ADR 0130, decision 9). Not exportable: a prefix names the Modal Volumes of one workspace,
    # and importing one would orphan the Sign-ins held there.
    Key("codex_pool_prefix", "Codex Sign-in Pool prefix", type="volume-prefix", seed_env=("CODEX_PROFILE_VOLUME_PREFIX",),
        default=DEFAULT_PREFIXES["codex"], validate=validators.volume_prefix, guard=prefix_guard("codex"), exportable=False, section="providers"),
    Key("claude_pool_prefix", "Claude Sign-in Pool prefix", type="volume-prefix", seed_env=("CLAUDE_PROFILE_VOLUME_PREFIX",),
        default=DEFAULT_PREFIXES["claude"], validate=validators.volume_prefix, guard=prefix_guard("claude"), exportable=False, section="providers"),
    # Status secrets (ADR 0130, decision 7): generated on first use, an existing .env value imported once.
    Key("codex_status_secret", "Codex status secret", secret=True, generated=True, seed_env=("CODEX_STATUS_SECRET",)),
    Key("claude_status_secret", "Claude status secret", secret=True, generated=True, seed_env=("CLAUDE_STATUS_SECRET",)),
    Key("t3_usage_secret", "T3 usage sync secret", secret=True, generated=True, seed_env=("T3_USAGE_SECRET",)),
    # SSH_AUTHORIZED_KEY in the environment never had an effect, so nothing is imported for it.
    Key("ssh_public_key", "Sandbox SSH public key", type="ssh-public-key", launch_env="SSH_AUTHORIZED_KEY", default=_tracked_ssh_public_key, validate=validators.ssh_public_key),
    # Sandbox resource limits (Host Defaults → Sandbox resources). Each sandbox type keeps its own values; a launch of
    # that type reads them, so a snapshot restore does too. Modal keeps its fixed request minimums. An unset OpenShell
    # limit adds no flag, so the device or gateway default applies.
    Key("modal_gvisor_cpu_limit", "Modal gVisor CPU limit", type="cpu-count", default="8", validate=validators.cpu_count, sandbox_type="modal-gvisor"),
    Key("modal_gvisor_memory_limit_gib", "Modal gVisor memory limit", type="memory-gib", default="16", validate=validators.memory_gib, sandbox_type="modal-gvisor"),
    Key("modal_vm_cpu_limit", "Modal VM CPU limit", type="cpu-count", default="8", validate=validators.cpu_count, sandbox_type="modal-vm"),
    Key("modal_vm_memory_limit_gib", "Modal VM memory limit", type="memory-gib", default="16", validate=validators.memory_gib, sandbox_type="modal-vm"),
    Key("openshell_cpu_limit", "OpenShell CPU limit", type="cpu-count", validate=validators.cpu_count, sandbox_type="openshell"),
    Key("openshell_memory_limit_gib", "OpenShell memory limit", type="memory-gib", validate=validators.memory_gib, sandbox_type="openshell"),
    Key("docker_cloud_size", "Docker Cloud size", type="sandbox-size", default="small", sandbox_type="docker-cloud",
        validate=validators.choice(tuple(name for name, _, _ in DOCKER_CLOUD_SIZES)),
        choices=tuple((name, f"{cpus} CPU, {memory_mib // 1024} GiB ({name})") for name, cpus, memory_mib in DOCKER_CLOUD_SIZES)),
    # The runtime GitHub copy of the Factory Backend (ADR 0130, decision 6); the deployment copies stay in .env.
    Key("gh_org_name", "GitHub organization", type="github-org", seed_env=("GH_ORG_NAME", "GH_ORG"), launch_env="GH_ORG_NAME", validate=validators.github_org),
    Key("gh_token", "GitHub token", type="github-token", secret=True, seed_env=("GH_TOKEN", "GITHUB_TOKEN"), launch_env="GH_TOKEN", validate=validators.github_token, verify=verify_github_token),
    # A Factory-owned GitHub App gives an OpenShell sandbox read and write access to exactly one repository (ADR 0202).
    # The private key stays on the Factory Host and is never a launch variable.
    Key("github_app_id", "GitHub App ID", type="github-app-id", section="connections", validate=validators.github_app_id),
    Key("github_app_installation_id", "GitHub App installation ID", type="github-app-installation", section="connections", validate=validators.github_app_installation_id),
    Key("github_app_private_key", "GitHub App private key", type="github-app-private-key", secret=True, section="connections", validate=validators.github_app_private_key, verify=verify_github_app_private_key),
    # OpenCode's Exa web search and Context7 integration (ADR 0126 amendment). One host-wide key each, delivered to
    # every host launch, including a snapshot restore, so a captured copy is replaced or cleared before startup.
    Key("exa_api_key", "Exa API key", secret=True, seed_env=("EXA_API_KEY",), launch_env="EXA_API_KEY", validate=validators.api_key, connection=True, section="connections"),
    Key("context7_api_key", "Context7 API key", secret=True, seed_env=("CONTEXT7_API_KEY",), launch_env="CONTEXT7_API_KEY", validate=validators.api_key, connection=True, section="connections"),
    # Docker Cloud Sandboxes (ADR 0210): one browser-approved OAuth session, refreshed on the Host and never
    # delivered to a sandbox. The dedicated Docker Connect panel reads and writes it; no generic field is shown.
    Key("docker_connection", "Docker Connection", secret=True, hidden=True, section="connections"),
    # Docker Cloud cannot pull GHCR; the image workflow mirrors each fingerprint to this Docker Hub repository.
    Key("docker_image_repository", "Docker image repository", section="connections", validate=validators.text),
    # Connections without a cheap read-only check: shape is validated locally and nothing is verified over the network.
    Key("tunnel_token", "Cloudflare tunnel token", type="tunnel-token", secret=True, seed_env=("CLOUDFLARE_TUNNEL_TOKEN",), launch_env="CLOUDFLARE_TUNNEL_TOKEN", validate=connection_validators.tunnel_token, connection=True),
    # Delivered only to factory-repository sandboxes (ADR 0208 decision 1). Every sandbox receives AGE_RECIPIENT, derived from it.
    Key("age_private_key", "Configuration-store decryption key", type="age-private-key", secret=True, seed_env=("AGE_PRIVATE_KEY", "SOPS_AGE_KEY"), launch_env="AGE_PRIVATE_KEY", validate=connection_validators.age_private_key, public_value=connection_validators.age_public_key, connection=True, launch_scope="factory-repository"),
    Key("staging_age_private_key", "Staging decryption key", type="age-private-key", secret=True, launch_env="STAGING_AGE_PRIVATE_KEY", validate=connection_validators.age_private_key, public_value=connection_validators.age_public_key, connection=True, launch_scope="factory-repository"),
    Key("resource_plane_admin_token", "Resource Plane admin token", type="resource-plane-token", secret=True, seed_env=("RESOURCE_PLANE_ADMIN_TOKEN",), launch_env="RESOURCE_PLANE_ADMIN_TOKEN", validate=connection_validators.admin_token, connection=True, launch_scope="factory-repository"),
    # An optional override; without one the Resource Plane is resources.<APPS_BASE_DOMAIN>, derived where it is used.
    Key("resource_plane_domain", "Resource Plane domain", type="resource-plane-domain", seed_env=("RESOURCE_PLANE_DOMAIN",), launch_env="RESOURCE_PLANE_DOMAIN", validate=validators.domain, derived=derived_resource_plane_domain, connection=True),
    # The Factory Host connection (ADR 0185): one verified record holding host, user, port, private key, and pinned
    # public keys. It has no generic field and is never imported from .env, because a complete, verified connection
    # includes key material that the environment only names by path.
    Key("factory_host_connection", "Factory Host connection", type="factory-host-connection", secret=True, hidden=True, managed=True, section="connections", launch_scope="factory-repository"),
)))
