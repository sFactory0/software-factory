"""Pure Caddyfile rendering, domain normalization, and upstream validation helpers."""

from __future__ import annotations

import os
import re
import urllib.parse

from sandbox.backend_addresses import DEFAULT_FACTORY_BACKEND_UPSTREAM

DEFAULT_WEB_UPSTREAM = "resources-web:3000"
DEFAULT_S3_UPSTREAM = "resources-seaweedfs:8333"
DEFAULT_RESOURCES_SUBDOMAIN = "resources"
# Public paths served by the Factory Backend rather than the Next.js dashboard. Sandboxes and trusted devices
# authenticate with scoped Bearer tokens, so these must bypass the dashboard's Basic Auth gate (ADR 0171, 0186).
DASHBOARD_CLI_PATHS = (
    "/launch /snapshot /health /api/version /api/sign-ins/sandbox/* "
    "/api/t3-usage/* /api/device-access/* /api/internal/maintenance/*"
)
# Once the Preview web container retires, the staging host keeps every /api/ path and the CLI paths on the backend.
PREVIEW_BACKEND_PATHS = " ".join(
    ["/api/*", *(path for path in DASHBOARD_CLI_PATHS.split() if not path.startswith("/api/"))]
)

SITES_IMPORT_PATTERN = re.compile(
    r"^\s*import\s+(?:/etc/caddy/sites/\*\.caddy|sites/\*\.caddy)\s*$",
    re.MULTILINE,
)
DNS_LABEL_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
DASHBOARD_CLI_PROXY_RE = re.compile(
    r"@sandbox_dashboard_cli\b.*?handle\s+@sandbox_dashboard_cli\s*\{.*?reverse_proxy\s+(\S+)",
    re.DOTALL,
)
DASHBOARD_PROXY_RE = re.compile(
    r"@sandbox_dashboard\s+host\s+\S+\s*.*?handle\s+@sandbox_dashboard\s*\{.*?reverse_proxy\s+(\S+)",
    re.DOTALL,
)


def render_base_caddyfile(email: str | None = None) -> str:
    """Renders root Caddyfile containing global options and sites import."""
    global_block = f"{{\n\temail {email.strip()}\n}}\n" if email and email.strip() else "{\n}\n"
    return f"{global_block}\nimport /etc/caddy/sites/*.caddy\n"


def format_caddy_route(domain: str, upstream: str) -> str:
    """Formats a standard Caddy reverse_proxy site block."""
    return f"{domain.strip().lower()} {{\n\treverse_proxy {upstream}\n}}\n"


def render_resource_plane_site(
    domain: str,
    upstream: str = DEFAULT_WEB_UPSTREAM,
    s3_domain: str | None = None,
    s3_upstream: str = DEFAULT_S3_UPSTREAM,
) -> str:
    """Renders the declarative Resource Plane site configuration file."""
    blocks = ["# Managed by modal-sandbox infra caddy\n", format_caddy_route(domain, upstream)]
    if s3_domain and s3_domain.strip():
        blocks.append("\n" + format_caddy_route(s3_domain, s3_upstream))
    return "".join(blocks)


def caddyfile_imports_sites(caddyfile_content: str) -> bool:
    """Checks whether Caddyfile imports modular /etc/caddy/sites/*.caddy files."""
    stripped = "\n".join(line.split("#", 1)[0] for line in caddyfile_content.splitlines())
    return bool(SITES_IMPORT_PATTERN.search(stripped))


def parse_caddyfile_domains(caddyfile_content: str) -> list[str]:
    """Parses site block domain names from Caddyfile text."""
    domains: list[str] = []
    for line in caddyfile_content.splitlines():
        cleaned = line.split("#", 1)[0].strip()
        if not cleaned or cleaned.startswith("{") or cleaned.startswith("}"):
            continue
        match = re.match(r"^([a-zA-Z0-9][-a-zA-Z0-9.]*\.[a-zA-Z]{2,}(?::\d+)?)\s*\{?", cleaned)
        if match:
            domains.append(match.group(1))
    return domains


def normalize_base_domain(raw_domain: str) -> str:
    """Normalizes and validates a base DNS domain (e.g. apps.example.com)."""
    cleaned = raw_domain.strip()
    if "://" in cleaned:
        parsed = urllib.parse.urlparse(cleaned)
        cleaned = parsed.netloc or parsed.path
    cleaned = cleaned.split("/", 1)[0].split(":", 1)[0].strip().lower().lstrip("*.").rstrip(".")
    labels = [part for part in cleaned.split(".") if part]
    if len(labels) < 2 or not all(DNS_LABEL_RE.match(lbl) for lbl in labels):
        raise ValueError(f"Invalid base domain '{raw_domain}'. Expected a DNS domain like 'apps.example.com'.")
    return ".".join(labels)


def resolve_apps_base_domain(
    base_domain: str | None = None,
    *,
    dotenv: dict[str, str] | None = None,
) -> str:
    """Resolves APPS_BASE_DOMAIN from explicit arg, os.environ, or .env."""
    raw = base_domain or os.environ.get("APPS_BASE_DOMAIN") or (dotenv or {}).get("APPS_BASE_DOMAIN")
    if not raw or not raw.strip():
        raise ValueError("Missing App Base Domain. Set APPS_BASE_DOMAIN in .env or pass --base-domain.")
    return normalize_base_domain(raw)


def resolve_default_resource_plane_domain(
    *,
    dotenv: dict[str, str] | None = None,
    allow_environ: bool = True,
) -> str | None:
    """Derives resources.<APPS_BASE_DOMAIN> when APPS_BASE_DOMAIN is configured."""
    raw = (
        (os.environ.get("APPS_BASE_DOMAIN") if allow_environ else None)
        or (dotenv or {}).get("APPS_BASE_DOMAIN")
    )
    if not raw or not raw.strip():
        return None
    try:
        return f"{DEFAULT_RESOURCES_SUBDOMAIN}.{normalize_base_domain(raw)}"
    except ValueError:
        return None


def resolve_cloudflare_dns_token(
    token: str | None = None,
    *,
    dotenv: dict[str, str] | None = None,
) -> str:
    """Resolves Cloudflare DNS-01 token from explicit arg, env, or .env."""
    env_map = dotenv or {}
    resolved = (
        token
        or os.environ.get("CLOUDFLARE_DNS_API_TOKEN")
        or env_map.get("CLOUDFLARE_DNS_API_TOKEN")
        or os.environ.get("CLOUDFLARE_API_TOKEN")
        or env_map.get("CLOUDFLARE_API_TOKEN")
    )
    if not resolved or not resolved.strip():
        raise ValueError(
            "Missing Cloudflare DNS API token. Set CLOUDFLARE_DNS_API_TOKEN (or CLOUDFLARE_API_TOKEN "
            "with Zone:DNS:Edit) in .env or pass --cf-dns-token."
        )
    return resolved.strip()


def sanitize_app_slug(name: str) -> str:
    """Derives a safe DNS/container slug from a repository or app name."""
    cleaned = re.sub(r"[^a-z0-9-]+", "-", name.strip().lower()).strip("-")
    cleaned = re.sub(r"-{2,}", "-", cleaned)
    return (cleaned[:63].strip("-") or "app") if cleaned else "app"


def validate_subdomain_label(label: str) -> str:
    """Normalizes and validates a single DNS subdomain label."""
    cleaned = label.strip().lower()
    if not DNS_LABEL_RE.match(cleaned):
        raise ValueError(
            f"Invalid subdomain label '{label}'. Use 1-63 lowercase alphanumeric characters or hyphens."
        )
    return cleaned


def is_subdomain_of(domain: str, base_domain: str) -> bool:
    """Returns True if domain equals base_domain or is a subdomain of it."""
    clean_domain = domain.strip().lower().rstrip(".")
    clean_base = normalize_base_domain(base_domain)
    return clean_domain == clean_base or clean_domain.endswith(f".{clean_base}")


def _validate_origin_parts(
    raw_url: str,
    *,
    default_scheme: str,
    base_domain: str | None,
    label: str,
) -> tuple[urllib.parse.SplitResult, bool]:
    cleaned = raw_url.strip()
    if not cleaned:
        raise ValueError(f"{label} must not be empty.")
    has_scheme = "://" in cleaned
    probe = cleaned if has_scheme else f"{default_scheme}://{cleaned}"
    parsed = urllib.parse.urlsplit(probe)
    if parsed.scheme not in ("http", "https") or not parsed.netloc or not parsed.hostname:
        raise ValueError(f"Invalid {label.lower()} '{raw_url}'.")
    if (parsed.path and parsed.path != "/") or parsed.query or parsed.fragment:
        raise ValueError(f"{label} '{raw_url}' must not include path, query, or fragment.")
    if base_domain and is_subdomain_of(parsed.hostname, base_domain):
        raise ValueError(
            f"{label} '{raw_url}' cannot target '{base_domain}' or its subdomains "
            "(would create a reverse-proxy loop)."
        )
    return parsed, has_scheme


def normalize_dashboard_upstream(raw_url: str, *, base_domain: str | None = None) -> str:
    """Normalizes and validates the Factory Backend upstream (Docker service:port or http(s) origin)."""
    cleaned = raw_url.strip()
    if "://" not in cleaned and ":" in cleaned:
        parsed, _ = _validate_origin_parts(
            cleaned,
            default_scheme="http",
            base_domain=base_domain,
            label="Dashboard upstream URL",
        )
        return parsed.netloc.lower()
    parsed, _ = _validate_origin_parts(
        cleaned,
        default_scheme="https",
        base_domain=base_domain,
        label="Dashboard upstream URL",
    )
    return f"{parsed.scheme.lower()}://{parsed.netloc.lower()}"


def normalize_dashboard_web_upstream(raw_url: str, *, base_domain: str | None = None) -> str:
    """Normalizes and validates a Next.js dashboard web upstream (Docker service or http(s) origin)."""
    parsed, has_scheme = _validate_origin_parts(
        raw_url,
        default_scheme="http",
        base_domain=base_domain,
        label="Dashboard web upstream",
    )
    return f"{parsed.scheme.lower()}://{parsed.netloc.lower()}" if has_scheme else parsed.netloc.lower()


def extract_dashboard_upstream(site_content: str) -> str | None:
    """Extracts an existing Factory Backend upstream from apps-wildcard.caddy."""
    cli_match = DASHBOARD_CLI_PROXY_RE.search(site_content)
    if cli_match:
        return cli_match.group(1).strip()
    match = DASHBOARD_PROXY_RE.search(site_content)
    return match.group(1).strip() if match else None


def _format_proxy_handle(
    matcher_name: str,
    matcher_decl: str,
    upstream: str,
    *,
    preserve_host: bool = False,
) -> str:
    host_line = "\t\t\theader_up Host {upstream_hostport}\n" if preserve_host else ""
    return (
        f"{matcher_decl}"
        f"\thandle @{matcher_name} {{\n"
        f"\t\treverse_proxy {upstream} {{\n"
        f"{host_line}"
        "\t\t\tflush_interval -1\n"
        "\t\t}\n"
        "\t}\n"
    )


def render_wildcard_site(
    base_domain: str,
    *,
    dashboard_upstream: str | None = None,
) -> str:
    """Renders the Caddy wildcard site block backed by Cloudflare DNS-01.

    The Factory Host keeps only the apex CLI/API paths to the Factory Backend; the apex browser
    surface is hosted on Vercel (ADR 0200), so no host dashboard web upstream or fallback exists.
    """
    clean = normalize_base_domain(base_domain)
    has_modal = bool(dashboard_upstream and dashboard_upstream.strip())

    handles: list[str] = []
    if has_modal:
        normalized_modal = normalize_dashboard_upstream(dashboard_upstream, base_domain=clean)
        cli_decl = (
            "\t@sandbox_dashboard_cli {\n"
            f"\t\thost {clean}\n"
            f"\t\tpath {DASHBOARD_CLI_PATHS}\n"
            "\t}\n"
        )
        handles.append(
            _format_proxy_handle(
                "sandbox_dashboard_cli",
                cli_decl,
                normalized_modal,
                preserve_host=normalized_modal.startswith("https://"),
            )
        )

    return (
        "# Managed by modal-sandbox infra caddy (wildcard ingress)\n"
        f"{clean}, *.{clean} {{\n"
        "\ttls {\n"
        "\t\tdns cloudflare {env.CLOUDFLARE_DNS_API_TOKEN}\n"
        "\t}\n"
        "\timport /etc/caddy/apps/*.caddy\n"
        f"{''.join(handles)}"
        "\thandle {\n"
        '\t\trespond "Not Found" 404\n'
        "\t}\n"
        "}\n"
    )


def _format_redirect_handle(matcher_name: str, matcher_decl: str, origin: str) -> str:
    # 302, not 301/308: the Preview alias can move, and a browser must not cache the redirect.
    return (
        f"{matcher_decl}"
        f"\thandle @{matcher_name} {{\n"
        f"\t\tredir {origin}{{uri}} 302\n"
        "\t}\n"
    )


def _browser_redirect_origin(origin: str) -> str:
    """Validates the origin a retired route redirects browser pages to: https, with no path, query or fragment."""
    parsed = urllib.parse.urlsplit(origin.strip())
    bare_path = parsed.path in ("", "/")
    if parsed.scheme != "https" or not parsed.hostname or not bare_path or parsed.query or parsed.fragment:
        raise ValueError(f"Browser redirect origin '{origin}' must be an https origin without a path.")
    return f"https://{parsed.netloc.lower()}"


def render_dashboard_split_route(
    fqdn: str,
    backend_upstream: str,
    web_upstream: str | None,
    *,
    matcher_name: str = "factory_staging",
    browser_redirect_origin: str | None = None,
) -> str:
    """Renders a host-matched snippet that splits API traffic to a backend from browser pages.

    Before the Preview web container retires, browser pages proxy to `web_upstream`, and only the CLI paths reach the
    backend. After it retires, pass `browser_redirect_origin` instead of a web upstream: the backend keeps every /api/
    path and the CLI paths, and each other browser path redirects to that origin with the same path and query.
    """
    if (web_upstream is None) == (browser_redirect_origin is None):
        raise ValueError("Pass exactly one of web_upstream or browser_redirect_origin.")
    clean_host = fqdn.strip().lower()
    normalized_backend = normalize_dashboard_upstream(backend_upstream)
    cli_matcher = f"{matcher_name}_cli"
    web_matcher = f"{matcher_name}_web"
    cli_decl = (
        f"\t@{cli_matcher} {{\n"
        f"\t\thost {clean_host}\n"
        f"\t\tpath {PREVIEW_BACKEND_PATHS if browser_redirect_origin is not None else DASHBOARD_CLI_PATHS}\n"
        "\t}\n"
    )
    web_decl = f"\t@{web_matcher} host {clean_host}\n"
    if browser_redirect_origin is not None:
        web_handle = _format_redirect_handle(web_matcher, web_decl, _browser_redirect_origin(browser_redirect_origin))
    elif web_upstream is not None:
        web_handle = _format_proxy_handle(web_matcher, web_decl, normalize_dashboard_web_upstream(web_upstream))
    else:  # pragma: no cover - the check above refuses this combination
        raise ValueError("Pass exactly one of web_upstream or browser_redirect_origin.")
    return (
        "# Managed by modal-sandbox infra dashboard --staging (Staging Factory)\n"
        + _format_proxy_handle(
            cli_matcher,
            cli_decl,
            normalized_backend,
            preserve_host=normalized_backend.startswith("https://"),
        )
        + web_handle
    )
