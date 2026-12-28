"""The Secrets Store route on the host API origin (ADR 0241): present only when configured, ahead of the catch-all."""

from __future__ import annotations

from sandbox.host_api._caddy import render_host_api_route

ORIGIN = "https://api.apps.example.com"
INTERNAL_BLOCK = (
    "@factory_host_api_secrets_internal {\n"
    "\thost api.apps.example.com\n"
    "\tpath /secrets-api/internal /secrets-api/internal/*\n"
    "}\n"
    "handle @factory_host_api_secrets_internal {\n"
    '\trespond "Not Found" 404\n'
    "}\n"
)


def test_no_secrets_route_unless_an_upstream_is_configured() -> None:
    assert "/secrets-api" not in render_host_api_route(ORIGIN)
    assert "/secrets-api" not in render_host_api_route(ORIGIN, secrets_store_upstream="  ")


def test_the_secrets_route_strips_its_prefix_and_precedes_the_catch_all() -> None:
    rendered = render_host_api_route(ORIGIN, secrets_store_upstream="172.24.0.1:8790")

    assert "path /secrets-api/*" in rendered
    assert "uri strip_prefix /secrets-api" in rendered
    assert "reverse_proxy 172.24.0.1:8790" in rendered
    assert rendered.index("handle @factory_host_api_secrets") < rendered.index('handle @factory_host_api {')


def test_the_public_edge_refuses_both_internal_paths_with_404_before_proxying() -> None:
    rendered = render_host_api_route(ORIGIN, secrets_store_upstream="172.24.0.1:8790")

    assert INTERNAL_BLOCK in rendered
    assert rendered.index("@factory_host_api_secrets_internal {") < rendered.index(
        "handle @factory_host_api_secrets {"
    )


def test_the_rest_of_the_route_is_unchanged_by_the_secrets_upstream() -> None:
    plain = render_host_api_route(ORIGIN)
    with_store = render_host_api_route(ORIGIN, secrets_store_upstream="172.24.0.1:8790")
    without_block = with_store.replace(
        INTERNAL_BLOCK
        + "@factory_host_api_secrets {\n\thost api.apps.example.com\n\tpath /secrets-api/*\n}\n"
        "handle @factory_host_api_secrets {\n\turi strip_prefix /secrets-api\n\treverse_proxy 172.24.0.1:8790\n}\n",
        "",
    )
    assert without_block == plain
