"""Caddy route snapshots, rendering, applying, and verification for host-service cutover (ADR 0248, issue #880 S5)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from urllib.parse import urlsplit

from sandbox._dashboard_env import (
    DEFAULT_DASHBOARD_REMOTE_DIR,
    DEFAULT_STAGING_REMOTE_DIR,
    DEFAULT_STAGING_SUBDOMAIN,
)
from sandbox.backend_addresses import (
    DEFAULT_FACTORY_BACKEND_CONTAINER,
    DEFAULT_FACTORY_BACKEND_UPSTREAM,
    DEFAULT_STAGING_BACKEND_CONTAINER,
    DEFAULT_STAGING_BACKEND_UPSTREAM,
    host_service_bind,
    host_service_role,
)
from sandbox.caddy_wildcard import (
    DEFAULT_CADDY_CONTAINER,
    DEFAULT_CADDY_DIR,
    DEFAULT_CADDY_NETWORK,
    render_wildcard_site,
)
from sandbox.host_api import render_host_api_route, resolve_host_api_origin
from sandbox.preview_release import preview_api_host_origin, staging_route_snippet

from ._transport import HostServiceError, SshHost

ROLE_OLD_CONTAINERS = {
    "live": DEFAULT_FACTORY_BACKEND_CONTAINER,
    "staging": DEFAULT_STAGING_BACKEND_CONTAINER,
}
ROLE_OLD_UPSTREAMS = {
    "live": DEFAULT_FACTORY_BACKEND_UPSTREAM,
    "staging": DEFAULT_STAGING_BACKEND_UPSTREAM,
}
ROLE_STACK_DIRS = {
    "live": DEFAULT_DASHBOARD_REMOTE_DIR,
    "staging": DEFAULT_STAGING_REMOTE_DIR,
}


@dataclass(frozen=True)
class RouteFileSpec:
    relative: str
    absolute: str
    previous: str
    cutover: str


@dataclass(frozen=True)
class RoutePlan:
    role: str
    base_domain: str
    old_container: str
    old_upstream: str
    new_upstream: str
    origins: tuple[str, ...]
    files: tuple[RouteFileSpec, ...]
    caddy_dir: str = DEFAULT_CADDY_DIR
    container_name: str = DEFAULT_CADDY_CONTAINER
    network: str = DEFAULT_CADDY_NETWORK

    def files_for(self, *, use_cutover: bool) -> dict[str, str]:
        return {
            item.relative: item.cutover if use_cutover else item.previous
            for item in self.files
        }


def container_for_role(role: str) -> str:
    return ROLE_OLD_CONTAINERS[host_service_role(role)]


def stack_env_path(role: str) -> str:
    return f"{ROLE_STACK_DIRS[host_service_role(role)]}/.env"


def _secrets_store_upstream(values: Mapping[str, str]) -> str | None:
    raw = str(values.get("SECRETS_STORE_UPSTREAM") or "").strip()
    return raw or None


def _read_previous(transport: SshHost, absolute: str, *, expected_upstream: str, marker: str) -> str:
    content = transport.read_file(absolute)
    if content is None or not content.strip():
        raise HostServiceError(f"Cutover requires an existing route file at {absolute}.")
    if expected_upstream not in content:
        raise HostServiceError(
            f"Route file {absolute} does not point at the container upstream {expected_upstream}."
        )
    if marker not in content:
        raise HostServiceError(
            f"Route file {absolute} does not match the configured host {marker!r}."
        )
    return content


def build_route_plan(
    role: str,
    *,
    base_domain: str,
    env_map: Mapping[str, str],
    transport: SshHost,
) -> RoutePlan:
    """Capture the current container routes and render their explicit host-service replacements."""
    clean_role = host_service_role(role)
    old_container = container_for_role(clean_role)
    old_upstream = ROLE_OLD_UPSTREAMS[clean_role]
    new_upstream = host_service_bind(clean_role, env_map)
    files: list[RouteFileSpec] = []
    if clean_role == "staging":
        fqdn = f"{DEFAULT_STAGING_SUBDOMAIN}.{base_domain}"
        relative = "conf/apps/factory-staging.caddy"
        absolute = f"{DEFAULT_CADDY_DIR}/{relative}"
        previous = _read_previous(
            transport, absolute, expected_upstream=old_upstream, marker=fqdn,
        )
        cutover = staging_route_snippet(fqdn, new_upstream, base_domain, web_upstream=None)
        files.append(RouteFileSpec(relative, absolute, previous, cutover))
        origins = (f"https://{fqdn}", preview_api_host_origin(base_domain))
    else:
        host_api_origin = resolve_host_api_origin(base_domain, dotenv=dict(env_map))
        host_api_host = urlsplit(host_api_origin).hostname or ""
        secrets_upstream = _secrets_store_upstream(env_map)
        wildcard_relative = "conf/sites/apps-wildcard.caddy"
        wildcard_absolute = f"{DEFAULT_CADDY_DIR}/{wildcard_relative}"
        wildcard_previous = _read_previous(
            transport, wildcard_absolute, expected_upstream=old_upstream, marker=base_domain,
        )
        host_api_relative = "conf/apps/factory-host-api.caddy"
        host_api_absolute = f"{DEFAULT_CADDY_DIR}/{host_api_relative}"
        host_api_previous = _read_previous(
            transport, host_api_absolute, expected_upstream=old_upstream, marker=host_api_host,
        )
        if "/secrets-api" in host_api_previous and secrets_upstream is None:
            raise HostServiceError(
                "The existing host API route serves /secrets-api but SECRETS_STORE_UPSTREAM is not configured; "
                "refusing cutover rather than dropping the Secrets Store route."
            )
        wildcard_cutover = render_wildcard_site(base_domain, dashboard_upstream=new_upstream)
        host_api_cutover = render_host_api_route(
            host_api_origin,
            factory_upstream=new_upstream,
            secrets_store_upstream=secrets_upstream,
            base_domain=base_domain,
        )
        files.extend(
            [
                RouteFileSpec(wildcard_relative, wildcard_absolute, wildcard_previous, wildcard_cutover),
                RouteFileSpec(host_api_relative, host_api_absolute, host_api_previous, host_api_cutover),
            ]
        )
        origins = (f"https://{base_domain}", host_api_origin.rstrip("/"))
    return RoutePlan(
        role=clean_role,
        base_domain=base_domain,
        old_container=old_container,
        old_upstream=old_upstream,
        new_upstream=new_upstream,
        origins=origins,
        files=tuple(files),
    )


def plan_from_state(state: Mapping[str, object]) -> RoutePlan:
    """Rebuild the route plan from saved cutover state without re-reading current route files."""
    try:
        role = host_service_role(str(state["role"]))
        routes = state["routes"]
        files = tuple(
            RouteFileSpec(
                relative=str(item["relative"]),
                absolute=f"{DEFAULT_CADDY_DIR}/{item['relative']}",
                previous=str(item["previous"]),
                cutover=str(item["cutover"]),
            )
            for item in routes  # type: ignore[union-attr]
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise HostServiceError(f"Host-service cutover state is invalid: {exc}") from None
    if not files:
        raise HostServiceError("Host-service cutover state has no saved route files.")
    return RoutePlan(
        role=role,
        base_domain=str(state["base_domain"]),
        old_container=str(state["old_container"]),
        old_upstream=str(state["old_upstream"]),
        new_upstream=str(state["new_upstream"]),
        origins=tuple(str(item) for item in state["origins"]),  # type: ignore[union-attr]
        files=files,
    )


def apply_route_plan(transport: SshHost, plan: RoutePlan, *, use_cutover: bool):
    """Apply the saved route snapshot or the host-service routes with recoverable Caddy validation/reload."""
    files = plan.files_for(use_cutover=use_cutover)
    route = None
    if plan.role == "staging":
        fqdn = f"{DEFAULT_STAGING_SUBDOMAIN}.{plan.base_domain}"
        route = (plan.files[0].relative, fqdn)
    result = transport.apply_ingress_configuration(
        files,
        route=route,
        caddy_dir=plan.caddy_dir,
        container_name=plan.container_name,
        network=plan.network,
    )
    if not getattr(result, "success", False):
        message = getattr(result, "message", "") or "unknown error"
        label = "cutover" if use_cutover else "restore"
        raise HostServiceError(f"Host-service route {label} failed: {message}")
    return result


__all__ = [
    "ROLE_OLD_CONTAINERS",
    "ROLE_OLD_UPSTREAMS",
    "ROLE_STACK_DIRS",
    "RouteFileSpec",
    "RoutePlan",
    "apply_route_plan",
    "build_route_plan",
    "container_for_role",
    "plan_from_state",
    "stack_env_path",
]
