import json

import httpx
import pytest

from sandbox.t3_connect._protocol import (
    AuthorizationPending,
    AuthorizationSlowDown,
    ErrorCategory,
    ProtocolError,
    T3ConnectProtocol,
    OAuthToken,
)

pytestmark = pytest.mark.slow_sandbox


def client(handler, sleeps=None):
    return T3ConnectProtocol(
        "https://clerk.example/oauth/device_authorization",
        "https://clerk.example/oauth/token",
        "https://relay.example",
        "client-123",
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
        sleep=(sleeps if sleeps is not None else lambda _: None),
    )


def test_device_authorization_wire_format_and_response():
    def handler(request):
        assert request.url.path == "/oauth/device_authorization"
        assert request.headers["content-type"].startswith("application/x-www-form-urlencoded")
        assert dict(request.content.decode().split("&")[i].split("=", 1)
                    for i in range(2)) == {"client_id": "client-123", "scope": "openid+profile+email+offline_access"}
        return httpx.Response(200, json={"device_code": "dc", "user_code": "AB-CD",
            "verification_uri": "https://clerk.example/device", "verification_uri_complete": "https://clerk.example/device?code=AB-CD",
            "expires_in": 600, "interval": 7})

    response = client(handler).device_authorization()
    assert response.device_code == "dc"
    assert response.interval == 7
    assert response.expires_in == 600


def test_polling_pending_then_slow_down_then_success():
    calls, intervals = [], []

    def handler(request):
        calls.append(dict(httpx.QueryParams(request.content.decode())))
        result = [{"error": "authorization_pending"}, {"error": "slow_down"},
                  {"access_token": "access", "refresh_token": "refresh", "expires_in": 3600}][len(calls)-1]
        return httpx.Response(400 if "error" in result else 200, json=result)

    c = client(handler, intervals.append)
    c._poll_interval = 3
    token = c.poll_token("device-code")
    assert token.access_token == "access"
    assert intervals == [3, 3, 8]
    assert calls[0] == {"grant_type": c.DEVICE_GRANT, "device_code": "device-code", "client_id": "client-123"}


def test_refresh_and_relay_requests_have_expected_payloads():
    seen = []

    def handler(request):
        seen.append(request)
        if request.url.path == "/oauth/token":
            assert dict(httpx.QueryParams(request.content.decode())) == {
                "grant_type": "refresh_token", "refresh_token": "secret-refresh", "client_id": "client-123"}
            return httpx.Response(200, json={"access_token": "new", "expires_in": 3600})
        assert request.headers["authorization"] == "Bearer access-secret"
        if request.method == "POST":
            assert json.loads(request.content) == {"proof": "signed-proof", "notificationsEnabled": False,
                "liveActivitiesEnabled": False, "managedTunnelsEnabled": True, "deviceId": "host-1"}
            return httpx.Response(200, json={"ok": True, "environmentId": "env-1",
                "cloudUserId": "user-1", "relayIssuer": "https://relay.example",
                "environmentCredential": "environment-secret", "cloudMintPublicKey": "public-key",
                "endpointRuntime": {"providerKind": "cloudflare_tunnel", "connectorToken": "connector-secret"}})
        if request.url.path == "/v1/environments":
            return httpx.Response(200, json={"environments": [{"environmentId": "env-1"}]})
        return httpx.Response(204)

    c = client(handler)
    assert c.refresh_token("secret-refresh").access_token == "new"
    assert c.create_link("access-secret", "signed-proof", managed_tunnels_enabled=True,
                         device_id="host-1")["ok"]
    assert c.list_links("access-secret")[0]["environmentId"] == "env-1"
    c.delete_link("access-secret", "env/1")
    c.release_tunnel("access-secret", "env-1")
    assert seen[-2].url.raw_path.endswith(b"env%2F1")
    assert seen[-1].url.path.endswith("env-1/tunnel")


@pytest.mark.parametrize("status,body,category", [
    (403, {"code": "environment_link_limit_exceeded", "maxTunnels": 3}, ErrorCategory.CAPACITY),
    (401, {"error": "invalid_grant"}, ErrorCategory.AUTH),
    (503, {}, ErrorCategory.TRANSIENT),
    (400, {"code": "environment_link_proof_invalid"}, ErrorCategory.FATAL),
])
def test_error_categories_are_structured_and_sanitized(status, body, category):
    def handler(_request):
        return httpx.Response(status, json=body)

    with pytest.raises(ProtocolError) as caught:
        client(handler).list_links("never-echo-token")
    assert caught.value.category is category
    assert "never-echo-token" not in str(caught.value)


def test_challenge_wire_format_matches_the_capabilities_in_the_link_proof():
    def handler(request):
        assert request.url.path == "/v1/client/environment-link-challenges"
        assert json.loads(request.content) == {"notificationsEnabled": True,
            "liveActivitiesEnabled": True, "managedTunnelsEnabled": True}
        return httpx.Response(200, json={"challenge": "signed-challenge", "expiresAt": "later"})
    assert client(handler).create_challenge("access")["challenge"] == "signed-challenge"


@pytest.mark.parametrize("error,exception", [("authorization_pending", AuthorizationPending),
                                           ("slow_down", AuthorizationSlowDown)])
def test_single_poll_leaves_pacing_to_the_durable_worker(error, exception):
    sleeps = []
    with pytest.raises(exception):
        client(lambda request: httpx.Response(400, json={"error": error}), sleeps.append).poll_once("device")
    assert not sleeps


def test_account_identity_uses_stable_subject_separately_from_display_email():
    import base64
    claims = base64.urlsafe_b64encode(json.dumps({"sub": "clerk-user-1", "email": "operator@example.com"}).encode()).decode().rstrip("=")
    token = OAuthToken("access", "refresh", f"header.{claims}.signature", 3600)
    assert token.user_id == "clerk-user-1"
    assert token.identity == "operator@example.com"


def test_deleting_an_already_revoked_registration_is_idempotent():
    client(lambda request: httpx.Response(404, json={"error": {"detail": "absent"}})).delete_link("access", "owned-environment")



def test_get_t3chat_link_wire_format_and_validation():
    def handler(request):
        assert request.method == "GET"
        assert request.url.path == "/v1/client/t3chat-link"
        assert request.headers["authorization"] == "Bearer secret-token"
        return httpx.Response(200, json={"available": True, "link": {"plan": "pro"}, "maxTunnelsOverride": 12})
    assert client(handler).get_t3chat_link("secret-token")["link"]["plan"] == "pro"

    for body in ({}, {"available": 1}, {"available": True, "link": {"plan": "enterprise"}},
                 {"available": True, "maxTunnelsOverride": True}):
        protocol = client(lambda _request, value=body: httpx.Response(200, json=value))
        with pytest.raises(ProtocolError, match="get t3chat link response"):
            protocol.get_t3chat_link("token")


def test_get_t3chat_link_auth_errors_are_sanitized():
    protocol = client(lambda _request: httpx.Response(403, json={"secret": "do-not-leak"}))
    with pytest.raises(ProtocolError) as error:
        protocol.get_t3chat_link("super-secret")
    assert error.value.category == ErrorCategory.AUTH
    assert "super-secret" not in str(error.value)
    assert "do-not-leak" not in str(error.value)
