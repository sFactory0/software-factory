"""The OpenCode dummy request: one tiny paid-model completion, exact request shape, and key-free error mapping."""

import json
from types import SimpleNamespace

import httpx
import pytest

from opencode_quota_support import CHAT_URL, KEY, account
from sandbox.quotas import _opencode
from sandbox.quotas._leases import ReadBack
from sandbox.quotas._models import QuotaError

pytestmark = pytest.mark.slow_sandbox


def test_ping_posts_one_non_streaming_completion_to_a_paid_go_model():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"choices": [{"message": {"content": "hi"}}]})

    account(handler).ping()
    assert len(seen) == 1
    request = seen[0]
    assert request.method == "POST" and str(request.url) == CHAT_URL
    assert request.headers["authorization"] == f"Bearer {KEY}"
    assert request.headers["content-type"] == "application/json"
    assert request.headers["x-opencode-session"] == "factory-quota-refresher"
    body = json.loads(request.content)
    assert body["model"] == _opencode.PING_MODEL == "mimo-v2.6-flash"
    assert body["stream"] is False
    assert 0 < body["max_tokens"] <= 32
    assert body["messages"] == [{"role": "user", "content": "Reply hi only."}]
    assert set(body) == {"model", "stream", "max_tokens", "messages"}


def test_the_ping_model_is_never_a_free_model():
    """Free models are refused outside OpenCode and are not known to start the allowance."""
    assert "free" not in _opencode.PING_MODEL.lower()


@pytest.mark.parametrize("status", [200, 201, 202, 204])
def test_any_2xx_answer_is_a_successful_ping(status):
    assert account(lambda request: httpx.Response(status)).ping() is None


@pytest.mark.parametrize("response,message", [
    (httpx.Response(401, json={"error": KEY}), "OpenCode rejected the API key. Check the OpenCode Sign-in in Settings → Providers."),
    (httpx.Response(403, json={"error": KEY}), "No active OpenCode Go subscription."),
    (httpx.Response(429, json={"error": KEY}), "OpenCode reports the allowance is exhausted."),
    (httpx.Response(500, text=KEY), "OpenCode is unavailable."),
    (httpx.Response(502, text=KEY), "OpenCode is unavailable."),
    (httpx.Response(503, json={"error": KEY}), "OpenCode is unavailable."),
    (httpx.Response(400, json={"error": KEY}), "OpenCode did not accept the dummy request (HTTP 400)."),
    (httpx.Response(404, text=KEY), "OpenCode did not accept the dummy request (HTTP 404)."),
])
def test_each_failure_status_maps_to_a_fixed_message_that_never_carries_the_key_or_body(response, message):
    with pytest.raises(QuotaError) as error:
        account(lambda request: response).ping()
    assert str(error.value) == message
    assert KEY not in str(error.value) and KEY not in repr(error.value)


@pytest.mark.parametrize("failure", [httpx.ConnectError, httpx.ReadTimeout, httpx.ConnectTimeout, httpx.RemoteProtocolError])
def test_network_failures_are_unavailable_and_hide_the_key(failure):
    def handler(request):
        raise failure(f"failed while sending {KEY}", request=request)

    with pytest.raises(QuotaError) as error:
        account(handler).ping()
    assert str(error.value) == "OpenCode is unavailable."
    assert error.value.__cause__ is None and error.value.__suppress_context__


def test_a_redirect_is_not_followed_so_the_key_is_never_forwarded():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(307, headers={"location": "https://elsewhere.example/steal"})

    with pytest.raises(QuotaError, match=r"HTTP 307"):
        account(handler).ping()
    assert [request.url.host for request in seen] == ["opencode.ai"]


@pytest.mark.parametrize("key", ["", "has space", "line\nbreak", "tab\there", "ünïcode-key"])
def test_an_implausible_key_is_rejected_without_a_request(key):
    seen = []
    client = _opencode.OpenCodeAccount(key, transport=httpx.MockTransport(lambda request: seen.append(request) or httpx.Response(200)))
    with pytest.raises(QuotaError, match="rejected the API key"):
        client.ping()
    assert seen == []


def test_open_lease_reads_only_the_leased_key_and_sends_it_only_as_the_bearer_token():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"usage": {"rolling": {"percent": 0}, "weekly": {"percent": 0},
                                                   "monthly": {"percent": 0}}})

    lease = SimpleNamespace(files={"key": KEY.encode("utf-8")})  # open_lease reads only a lease's files.
    with _opencode.open_lease(lease, ReadBack(), transport=httpx.MockTransport(handler)) as account:
        account.fetch_numbers()
    assert [request.headers["authorization"] for request in seen] == [f"Bearer {KEY}"]
