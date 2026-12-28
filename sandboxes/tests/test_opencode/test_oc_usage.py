"""The usage-endpoint seam: status mapping, request shape, and key-free errors (synthetic transport only)."""

import httpx
import pytest

from sandbox.opencode import KeyRejected, SubscriptionRequired, Unavailable, fetch_usage
from sandbox.opencode import _usage

from opencode_support import KEY

pytestmark = pytest.mark.slow_sandbox


def transport(handler):
    return httpx.MockTransport(handler)


def test_success_returns_the_parsed_body_and_sends_a_bearer_get():
    seen = []
    body = {"usage": {
        "rolling": {"status": "ok", "percent": 12, "resetsAt": "2026-12-01T15:00:00.000Z"},
        "weekly": {"status": "ok", "percent": 3, "resetsAt": "2026-12-07T00:00:00.000Z"},
        "monthly": {"status": "ok", "percent": 1, "resetsAt": "2026-12-20T00:00:00.000Z"},
    }}
    def handler(request):
        seen.append(request)
        return httpx.Response(200, json=body)
    assert fetch_usage(KEY, transport=transport(handler)) == body
    request = seen[0]
    assert request.method == "GET" and str(request.url) == "https://opencode.ai/inference/go/v1/usage"
    assert request.headers["authorization"] == f"Bearer {KEY}"


def test_rejected_and_unsubscribed_keys_are_distinguished():
    with pytest.raises(KeyRejected):
        fetch_usage(KEY, transport=transport(lambda r: httpx.Response(401, json={"error": "nope"})))
    entitlement = {"type": "error", "error": {"type": "EntitlementError", "message": "OpenCode Go subscription required."}}
    with pytest.raises(SubscriptionRequired):
        fetch_usage(KEY, transport=transport(lambda r: httpx.Response(403, json=entitlement)))


@pytest.mark.parametrize("response", [
    httpx.Response(500), httpx.Response(502, text="bad gateway"), httpx.Response(429), httpx.Response(404),
    httpx.Response(204), httpx.Response(200, text="<html>not json</html>"),
    httpx.Response(200, json={}), httpx.Response(200, json=[]), httpx.Response(200, json={"usage": "x"}),
])
def test_everything_else_is_a_transient_unavailable_not_a_verdict(response):
    with pytest.raises(Unavailable):
        fetch_usage(KEY, transport=transport(lambda r: response))


@pytest.mark.parametrize("error", [httpx.ConnectTimeout("t"), httpx.ReadTimeout("t"), httpx.ConnectError("c"), OSError("down")])
def test_network_failures_are_unavailable_and_do_not_leak_the_key(error):
    def handler(request):
        raise error
    with pytest.raises(Unavailable) as caught:
        fetch_usage(KEY, transport=transport(handler))
    assert KEY not in str(caught.value) and caught.value.__cause__ is None


@pytest.mark.parametrize("bad", ["", "has space", "tab\tkey", "new\nline", "ünïcode", "x\x00y"])
def test_a_value_that_cannot_be_a_header_is_rejected_without_a_request(bad):
    def handler(request):
        pytest.fail("No request may be made for an impossible key")
    with pytest.raises(KeyRejected, match="not a valid header value"):
        fetch_usage(bad, transport=transport(handler))


def test_every_error_message_is_free_of_the_key():
    for status in (401, 403, 500):
        with pytest.raises((KeyRejected, SubscriptionRequired, Unavailable)) as caught:
            fetch_usage(KEY, transport=transport(lambda r, s=status: httpx.Response(s, text=f"echo {KEY}")))
        assert KEY not in str(caught.value)


def test_timeouts_are_bounded():
    assert _usage.TIMEOUT.connect <= 10 and _usage.TIMEOUT.read <= 30
