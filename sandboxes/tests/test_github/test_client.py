"""The shared GitHub seam: one policy for headers, redirects, pagination and failures."""

from __future__ import annotations

import pytest

from github_transport_support import (
    ScriptedTransport,
    body_response,
    json_response,
    redirect_response,
)
from sandbox.github import GitHubClient, GitHubError, GitHubTransportError, next_link

pytestmark = pytest.mark.slow_sandbox


def test_requests_carry_the_shared_auth_version_and_encoding_headers():
    transport = ScriptedTransport(json_response({"ok": True}))
    client = GitHubClient(
        "secret-token", user_agent="software-factory-tests", transport=transport
    )
    response = client.request(
        "GET",
        "/repos/owner/repo/issues",
        params={"state": "open", "page": 2},
    )
    request = transport.requests[0]
    assert request.method == "GET"
    assert (
        request.url
        == "https://api.github.com/repos/owner/repo/issues?state=open&page=2"
    )
    assert request.headers["Authorization"] == "Bearer secret-token"
    assert request.headers["Accept"] == "application/vnd.github+json"
    assert request.headers["X-GitHub-Api-Version"] == "2022-11-28"
    assert request.headers["User-Agent"] == "software-factory-tests"
    assert response.json() == {"ok": True}


def test_a_client_without_a_token_sends_no_authorization_header():
    transport = ScriptedTransport(json_response({}))
    GitHubClient(None, transport=transport).request("GET", "/user")
    assert "Authorization" not in transport.requests[0].headers


def test_redirects_are_refused_and_never_followed_with_a_token():
    transport = ScriptedTransport(
        redirect_response("https://evil.example/steal"),
        json_response({"unexpected": True}),
    )
    with pytest.raises(GitHubError) as failure:
        GitHubClient("secret-token", transport=transport).request(
            "GET", "/repos/owner/repo"
        )
    assert failure.value.status == 302
    assert failure.value.definitive is False
    assert len(transport.requests) == 1
    assert "secret-token" not in str(failure.value)


def test_download_follows_a_redirect_without_the_token_and_returns_the_body():
    transport = ScriptedTransport(
        redirect_response("https://codeload.github.com/owner/repo/legacy.tar.gz"),
        body_response(b"archive-bytes"),
    )
    data = GitHubClient("secret-token", transport=transport).download(
        "/repos/owner/repo/tarball/main", max_bytes=1000
    )
    assert data == b"archive-bytes"
    assert transport.requests[0].headers["Authorization"] == "Bearer secret-token"
    assert "Authorization" not in transport.requests[1].headers
    assert (
        transport.requests[1].url
        == "https://codeload.github.com/owner/repo/legacy.tar.gz"
    )


def test_download_rejects_an_oversized_body_without_quoting_it():
    transport = ScriptedTransport(body_response(b"x" * 20))
    with pytest.raises(GitHubError) as failure:
        GitHubClient("secret-token", transport=transport).download(
            "/repos/owner/repo/tarball/main", max_bytes=10
        )
    assert failure.value.kind == "too_large"
    assert failure.value.definitive is False
    assert "x" not in str(failure.value)


def test_paged_follows_link_headers_and_stops_at_max_pages():
    transport = ScriptedTransport(
        json_response(
            [{"number": 1}],
            headers={"Link": '<https://api.github.com/items?page=2>; rel="next"'},
        ),
        json_response(
            [{"number": 2}],
            headers={"Link": '<https://api.github.com/items?page=3>; rel="next"'},
        ),
        json_response([{"number": 3}]),
    )
    client = GitHubClient("secret-token", transport=transport)
    pages = [
        response.json() for response in client.paged("/items", params={"per_page": 100})
    ]
    assert pages == [[{"number": 1}], [{"number": 2}], [{"number": 3}]]
    assert transport.requests[0].url == "https://api.github.com/items?per_page=100"
    assert transport.requests[1].url == "https://api.github.com/items?page=2"
    assert (
        len(
            list(
                GitHubClient(
                    "secret-token",
                    transport=ScriptedTransport(
                        *[
                            json_response(
                                [],
                                headers={
                                    "Link": '<https://api.github.com/x?page=2>; rel="next"'
                                },
                            )
                        ]
                        * 2
                    ),
                ).paged("/x", max_pages=2)
            )
        )
        == 2
    )


def test_next_link_ignores_other_relations_and_missing_headers():
    assert (
        next_link({"link": '<https://api.github.com/a?page=2>; rel="next"'})
        == "https://api.github.com/a?page=2"
    )
    assert (
        next_link(
            {
                "Link": '<https://api.github.com/a?page=1>; rel="prev", <https://api.github.com/a?page=3>; rel="next"'
            }
        )
        == "https://api.github.com/a?page=3"
    )
    assert next_link({"link": '<https://api.github.com/a?page=1>; rel="last"'}) is None
    assert next_link({}) is None


def test_transport_failures_keep_their_kind_and_hide_their_text():
    transport = ScriptedTransport(RuntimeError("token=secret-token"))
    with pytest.raises(GitHubTransportError) as failure:
        GitHubClient("secret-token", transport=transport).request("GET", "/user")
    assert failure.value.kind == "RuntimeError"
    assert failure.value.status is None and failure.value.definitive is False
    assert "secret-token" not in str(failure.value)


def test_definiteness_comes_from_the_http_status():
    for status, expected in (
        (401, True),
        (404, True),
        (422, True),
        (500, False),
        (302, False),
    ):
        transport = ScriptedTransport(
            json_response({"message": "private detail"}, status=status)
        )
        with pytest.raises(GitHubError) as failure:
            GitHubClient("secret-token", transport=transport).request("GET", "/user")
        assert failure.value.definitive is expected
        assert "private detail" not in str(failure.value)


def json_response_obj(body: bytes):
    from sandbox.github import GitHubResponse

    return GitHubResponse(
        status=200, headers={}, body=body, url="https://api.github.com/download"
    )


def test_the_httpx_adapter_stops_at_the_byte_limit_and_drops_the_token_on_redirect():
    import httpx

    from sandbox.github import HttpxTransport

    seen = []

    def handler(request):
        seen.append(request)
        if len(seen) == 1:
            return httpx.Response(302, headers={"Location": "https://evil.example/steal"})
        return httpx.Response(200, content=b"x" * 100)

    client = GitHubClient(
        "secret-token",
        transport=HttpxTransport(httpx.MockTransport(handler)),
    )
    with pytest.raises(GitHubError) as failure:
        client.download("/repos/owner/repo/tarball/main", max_bytes=10)
    assert failure.value.kind == "too_large"
    assert len(seen) == 2
    assert seen[0].headers["Authorization"] == "Bearer secret-token"
    assert "Authorization" not in seen[1].headers


def test_graphql_posts_the_query_and_returns_the_data_envelope():
    import json

    transport = ScriptedTransport(json_response({"data": {"repository": None}}))
    response = GitHubClient("secret-token", transport=transport).graphql(
        "query($owner: String!) { repository(owner: $owner) { name } }",
        {"owner": "acme"},
    )
    assert response == {"data": {"repository": None}}
    request = transport.requests[0]
    assert (request.method, request.url) == ("POST", "https://api.github.com/graphql")
    assert json.loads(request.body) == {
        "query": "query($owner: String!) { repository(owner: $owner) { name } }",
        "variables": {"owner": "acme"},
    }
