"""Where the Factory Backends and the Deployment Backend are reached (issue #880, S1).

With no configuration every caller keeps its Docker DNS default. A configured address moves each caller that reads it.
"""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from sandbox import backend_addresses as addresses
from sandbox import preview_release
from sandbox._dashboard_env import build_staging_remote_env
from sandbox.caddy_wildcard import normalize_dashboard_upstream, render_wildcard_site
from sandbox.deployment_stack import _service
from sandbox.host_api import render_host_api_route, render_preview_api_route

SEAM_VARIABLES = (
    addresses.FACTORY_BACKEND_UPSTREAM_VAR,
    addresses.STAGING_BACKEND_UPSTREAM_VAR,
    addresses.DEPLOYMENT_BACKEND_URL_VAR,
)


@pytest.fixture(autouse=True)
def unconfigured(monkeypatch):
    # Operator settings in the shell must not change a default under test.
    for name in SEAM_VARIABLES:
        monkeypatch.delenv(name, raising=False)


def test_defaults_are_the_docker_dns_names_the_factory_host_uses_today():
    assert addresses.DEFAULT_FACTORY_BACKEND_UPSTREAM == "factory-backend:8000"
    assert addresses.DEFAULT_STAGING_BACKEND_UPSTREAM == "factory-staging-backend:8000"
    assert addresses.DEFAULT_DEPLOYMENT_BACKEND_URL == "http://deployment-backend-api:8000"
    assert addresses.DEFAULT_DEPLOYMENT_BACKEND_UPSTREAM == "deployment-backend-api:8000"
    assert addresses.DEFAULT_FACTORY_BACKEND_CONTAINER == "factory-backend"
    assert addresses.DEFAULT_STAGING_BACKEND_CONTAINER == "factory-staging-backend"


def test_unconfigured_readers_return_the_defaults():
    assert addresses.factory_backend_upstream() == "factory-backend:8000"
    assert addresses.factory_backend_origin() == "http://factory-backend:8000"
    assert addresses.staging_backend_upstream() == "factory-staging-backend:8000"
    assert addresses.staging_backend_origin() == "http://factory-staging-backend:8000"
    assert addresses.deployment_backend_origin() == "http://deployment-backend-api:8000"


def test_values_supply_a_seam_when_the_process_environment_does_not():
    values = {addresses.STAGING_BACKEND_UPSTREAM_VAR: "127.0.0.1:18002"}
    assert addresses.staging_backend_upstream(values) == "127.0.0.1:18002"
    assert addresses.staging_backend_origin(values) == "http://127.0.0.1:18002"


def test_the_process_environment_wins_over_values(monkeypatch):
    monkeypatch.setenv(addresses.STAGING_BACKEND_UPSTREAM_VAR, "127.0.0.1:18003")
    assert addresses.staging_backend_upstream({addresses.STAGING_BACKEND_UPSTREAM_VAR: "127.0.0.1:18002"}) == (
        "127.0.0.1:18003"
    )


def test_a_blank_value_falls_back_to_the_default(monkeypatch):
    monkeypatch.setenv(addresses.FACTORY_BACKEND_UPSTREAM_VAR, "   ")
    assert addresses.factory_backend_upstream() == "factory-backend:8000"


@pytest.mark.parametrize(
    ("raw", "origin"),
    [
        ("127.0.0.1:8000", "http://127.0.0.1:8000"),
        ("https://api.example.com/", "https://api.example.com"),
        ("api.example.com", "https://api.example.com"),
    ],
)
def test_origin_takes_the_scheme_rule_of_the_caddy_upstream(monkeypatch, raw, origin):
    monkeypatch.setenv(addresses.FACTORY_BACKEND_UPSTREAM_VAR, raw)
    assert addresses.factory_backend_origin() == origin


@pytest.mark.parametrize("raw", ["127.0.0.1:8000", "https://api.example.com/", "api.example.com"])
def test_origin_agrees_with_the_normalizer_that_renders_the_caddy_route(monkeypatch, raw):
    monkeypatch.setenv(addresses.FACTORY_BACKEND_UPSTREAM_VAR, raw)
    normalized = normalize_dashboard_upstream(raw)
    expected = normalized if "://" in normalized else f"http://{normalized}"
    assert addresses.factory_backend_origin() == expected


def test_deployment_origin_drops_a_trailing_slash(monkeypatch):
    monkeypatch.setenv(addresses.DEPLOYMENT_BACKEND_URL_VAR, "http://127.0.0.1:18001/")
    assert addresses.deployment_backend_origin() == "http://127.0.0.1:18001"


def test_the_deployment_probe_asks_the_configured_backend_for_its_health(monkeypatch):
    monkeypatch.setenv(addresses.DEPLOYMENT_BACKEND_URL_VAR, "http://127.0.0.1:18001/")
    response = Mock(status_code=200)
    response.json.return_value = {"revision": "abc123"}
    with patch.object(_service.httpx, "get", return_value=response) as get:
        result = _service._default_probe({})
    assert get.call_args.args[0] == "http://127.0.0.1:18001/health"
    assert result["running_backend_commit"] == "abc123"


def test_the_default_deployment_probe_keeps_the_docker_name():
    response = Mock(status_code=200)
    response.json.return_value = {}
    with patch.object(_service.httpx, "get", return_value=response) as get:
        _service._default_probe({})
    assert get.call_args.args[0] == "http://deployment-backend-api:8000/health"


def test_the_preview_snippet_keeps_the_default_api_route_byte_for_byte():
    snippet = preview_release.staging_route_snippet(
        "staging.apps.example.com", "http://factory-staging-backend:8000", "apps.example.com", web_upstream=None,
    )
    assert "\treverse_proxy factory-staging-backend:8000 {" in snippet
    assert snippet.endswith("\n" + render_preview_api_route("apps.example.com"))


def test_the_preview_snippet_routes_both_hosts_to_a_configured_https_origin():
    snippet = preview_release.staging_route_snippet(
        "staging.apps.example.com", "https://preview.example.net", "apps.example.com", web_upstream=None,
    )
    assert "\treverse_proxy https://preview.example.net {" in snippet
    assert "\treverse_proxy preview.example.net {" not in snippet
    # The browser route's proxy block and the Preview API block name one https origin, so both keep its Host header.
    assert snippet.count("header_up Host {upstream_hostport}") == 2


def test_retiring_the_preview_web_uses_the_backend_origin_the_run_was_given(monkeypatch):
    routed: list = []

    def fake_route(_target, _slug, _fqdn, backend, **kwargs):
        routed.append((backend, kwargs["route_content"]))
        return True, "ok"

    def fake_run(_cmd, **_kwargs):
        return SimpleNamespace(returncode=0, stdout="PREVIEW_WEB_RETIRED\n", stderr="")

    monkeypatch.setattr(preview_release, "ensure_app_caddy_route", fake_route)
    monkeypatch.setattr(preview_release.subprocess, "run", fake_run)
    cfg = SimpleNamespace(host="203.0.113.10", user="root", port=22, key_path=Path("/tmp/k"))
    preview_release.retire_preview_web(cfg, "apps.example.com", backend_origin="http://127.0.0.1:18002")
    assert routed[0][0] == "http://127.0.0.1:18002"
    assert "reverse_proxy http://127.0.0.1:18002 {" in routed[0][1]
    assert "reverse_proxy 127.0.0.1:18002 {" in routed[0][1]


def test_the_staging_control_plane_follows_the_configured_preview_backend(tmp_path):
    env = build_staging_remote_env(
        tmp_path,
        {
            addresses.STAGING_BACKEND_UPSTREAM_VAR: "127.0.0.1:18002",
            "FACTORY_DASHBOARD_VERCEL_PROJECT_ID": "prj-dashboard",
        },
        base_domain="apps.example.com",
        username="operator",
        password="secret",
        dashboard_commit=None,
    )
    assert env["SANDBOX_CONTROL_PLANE_URL"] == "http://127.0.0.1:18002"
    assert env["FACTORY_BACKEND_CONTAINER_NAME"] == "factory-staging-backend"


def test_the_host_api_routes_to_the_configured_factory_backend(monkeypatch):
    monkeypatch.setenv(addresses.FACTORY_BACKEND_UPSTREAM_VAR, "127.0.0.1:8000")
    content = render_host_api_route("https://api.apps.example.com")
    assert "reverse_proxy 127.0.0.1:8000 {" in content
    assert "reverse_proxy deployment-backend-api:8000" in content


def test_the_default_host_api_and_preview_routes_keep_their_previous_text():
    # Pinned to the text origin/main renders with no configuration, so a Factory Host route is not rewritten.
    content = render_host_api_route("https://api.apps.example.com")
    assert (
        "handle @factory_host_api_factory {\n"
        "\treverse_proxy factory-backend:8000 {\n"
        "\t\tflush_interval -1\n"
        "\t}\n"
        "}\n"
    ) in content
    assert render_preview_api_route("apps.example.com") == (
        "@factory_preview_api_factory {\n"
        "\thost preview-api.apps.example.com\n"
        "\tpath /api/* /launch* /snapshot* /health\n"
        "}\n"
        "handle @factory_preview_api_factory {\n"
        "\treverse_proxy factory-staging-backend:8000 {\n"
        "\t\tflush_interval -1\n"
        "\t}\n"
        "}\n"
        "@factory_preview_api host preview-api.apps.example.com\n"
        "handle @factory_preview_api {\n"
        '\trespond "Not Found" 404\n'
        "}\n"
    )
    assert "header_up" not in content


def test_an_https_factory_upstream_keeps_its_own_host_header(monkeypatch):
    monkeypatch.setenv(addresses.FACTORY_BACKEND_UPSTREAM_VAR, "https://factory.example.net/")
    content = render_host_api_route("https://api.apps.example.com")
    assert (
        "handle @factory_host_api_factory {\n"
        "\treverse_proxy https://factory.example.net {\n"
        "\t\theader_up Host {upstream_hostport}\n"
        "\t\tflush_interval -1\n"
        "\t}\n"
        "}\n"
    ) in content


def test_a_host_port_factory_upstream_has_no_host_override(monkeypatch):
    monkeypatch.setenv(addresses.FACTORY_BACKEND_UPSTREAM_VAR, "127.0.0.1:8000")
    content = render_host_api_route("https://api.apps.example.com")
    # The block origin/main renders for a host:port upstream, unchanged.
    assert (
        "handle @factory_host_api_factory {\n"
        "\treverse_proxy 127.0.0.1:8000 {\n"
        "\t\tflush_interval -1\n"
        "\t}\n"
        "}\n"
    ) in content
    assert "header_up" not in content


def test_a_bare_hostname_factory_upstream_renders_as_https_like_the_apex_route(monkeypatch):
    # A bare hostname is HTTPS on the apex route; the host API route must name the same backend the same way.
    monkeypatch.setenv(addresses.FACTORY_BACKEND_UPSTREAM_VAR, "api.example.com")
    content = render_host_api_route("https://api.apps.example.com")
    assert (
        "handle @factory_host_api_factory {\n"
        "\treverse_proxy https://api.example.com {\n"
        "\t\theader_up Host {upstream_hostport}\n"
        "\t\tflush_interval -1\n"
        "\t}\n"
        "}\n"
    ) in content
    apex = render_wildcard_site("apps.example.com", dashboard_upstream="api.example.com")
    assert "reverse_proxy https://api.example.com {\n\t\t\theader_up Host {upstream_hostport}\n" in apex


def test_the_host_api_factory_upstream_refuses_the_base_domain_like_the_apex_route():
    # The apex route refuses an upstream under its base domain (a reverse-proxy loop); the host API route does too.
    with pytest.raises(ValueError):
        render_host_api_route(
            "https://api.apps.example.com",
            factory_upstream="api.apps.example.com",
            base_domain="apps.example.com",
        )


def test_a_bare_hostname_preview_upstream_renders_as_https_like_the_browser_route(monkeypatch):
    monkeypatch.setenv(addresses.STAGING_BACKEND_UPSTREAM_VAR, "preview.example.net")
    api = render_preview_api_route("apps.example.com")
    assert "reverse_proxy https://preview.example.net {\n\t\theader_up Host {upstream_hostport}\n" in api
    snippet = preview_release.staging_route_snippet(
        "staging.apps.example.com", addresses.staging_backend_origin(), "apps.example.com", web_upstream=None,
    )
    assert snippet.count("reverse_proxy https://preview.example.net {") == 2
    assert snippet.count("header_up Host {upstream_hostport}") == 2


def test_a_no_port_http_preview_origin_keeps_http_on_both_preview_hosts(monkeypatch):
    # An http origin without a port must not become a bare hostname, which the normalizer would render as https.
    monkeypatch.setenv(addresses.STAGING_BACKEND_UPSTREAM_VAR, "http://preview.example.net")
    snippet = preview_release.staging_route_snippet(
        "staging.apps.example.com", addresses.staging_backend_origin(), "apps.example.com", web_upstream=None,
    )
    assert snippet.count("reverse_proxy http://preview.example.net {") == 2
    assert "reverse_proxy https://" not in snippet
    assert "header_up" not in snippet
    assert "reverse_proxy preview.example.net {" not in snippet


def test_an_http_preview_origin_with_a_port_keeps_the_host_port_api_form(monkeypatch):
    monkeypatch.setenv(addresses.STAGING_BACKEND_UPSTREAM_VAR, "http://127.0.0.1:18002")
    snippet = preview_release.staging_route_snippet(
        "staging.apps.example.com", addresses.staging_backend_origin(), "apps.example.com", web_upstream=None,
    )
    assert "\treverse_proxy 127.0.0.1:18002 {\n\t\tflush_interval -1\n" in snippet
    assert "reverse_proxy http://127.0.0.1:18002 {" in snippet


def test_an_https_preview_upstream_keeps_its_own_host_header(monkeypatch):
    block = "\treverse_proxy https://preview.example.net {\n\t\theader_up Host {upstream_hostport}\n\t\tflush_interval -1\n"
    assert block in render_preview_api_route("apps.example.com", upstream="https://preview.example.net")
    monkeypatch.setenv(addresses.STAGING_BACKEND_UPSTREAM_VAR, "https://preview.example.net")
    assert block in render_preview_api_route("apps.example.com")


@pytest.mark.parametrize("blank", ["", "   ", "/"])
def test_a_blank_deployment_url_is_unset_for_the_probe(monkeypatch, blank):
    monkeypatch.setenv(addresses.DEPLOYMENT_BACKEND_URL_VAR, blank)
    assert addresses.deployment_backend_origin() == "http://deployment-backend-api:8000"
    response = Mock(status_code=200)
    response.json.return_value = {}
    with patch.object(_service.httpx, "get", return_value=response) as get:
        _service._default_probe({})
    # An absolute URL: a blank value must never yield a relative /health request.
    assert get.call_args.args[0] == "http://deployment-backend-api:8000/health"


def test_a_blank_environment_value_defers_to_the_values(monkeypatch):
    monkeypatch.setenv(addresses.STAGING_BACKEND_UPSTREAM_VAR, "   ")
    assert addresses.staging_backend_upstream({addresses.STAGING_BACKEND_UPSTREAM_VAR: "127.0.0.1:18002"}) == (
        "127.0.0.1:18002"
    )
