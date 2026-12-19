"""The REST contract: public views only, login dispatch through a LoginFlow, and 400/404/409 error mapping."""

import sys
import types

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sandbox.sign_ins import create_router
from sandbox.sign_ins import _flows
from sign_in_support import SYNTHETIC_FILES

pytestmark = pytest.mark.slow_sandbox


SECRET_MARKERS = ("synthetic-access", "synthetic-refresh", "synthetic-opencode-key", "synthetic-route-key",
                  "synthetic-verifier")


class FakeFlow:
    """A LoginFlow that drives each attempt through the service, the way the real flows do."""

    def __init__(self):
        self.calls = []

    def begin(self, signs, sign_in):
        self.calls.append(("begin", sign_in["id"]))
        attempt = signs.begin_login(sign_in["id"])
        return signs.update_login(sign_in["id"], attempt["id"], status="pending",
                                  authorization_url="https://claude.example/authorize")

    def poll(self, signs, sign_in):
        self.calls.append(("poll", sign_in["id"]))
        return signs.login_attempt(sign_in["id"])

    def submit_code(self, signs, sign_in, code):
        self.calls.append(("code", sign_in["id"]))
        if "#" not in code:
            raise ValueError("Paste the code and state")
        attempt = signs.login_attempt(sign_in["id"])
        signs.claim_code_exchange(sign_in["id"], attempt["id"])
        return signs.publish_login(sign_in["id"], attempt["id"], SYNTHETIC_FILES[sign_in["provider"]],
                                   "route@example.test", "route@example.test")

    def cancel(self, signs, sign_in):
        self.calls.append(("cancel", sign_in["id"]))
        return signs.cancel_login(sign_in["id"])

    def set_key(self, signs, sign_in, key):
        self.calls.append(("key", sign_in["id"]))
        hint = key[-4:] if len(key) >= 12 else ""
        return signs.set_credentials(sign_in["id"], {"key": key.encode("utf-8")}, account_hint=hint)

    def check(self, signs, sign_in):
        self.calls.append(("check", sign_in["id"]))
        return {}


@pytest.fixture
def flow():
    return FakeFlow()


@pytest.fixture
def client(signs, flow):
    app = FastAPI()
    app.include_router(create_router(signs, flow_for=lambda provider: flow))
    return TestClient(app)


def _card(signs, provider, name="Ops"):
    account = signs.create_account(provider, name)
    return account["id"], account["sign_ins"][0]["id"]


def _assert_no_secrets(response):
    assert not any(marker in response.text for marker in SECRET_MARKERS), response.text


def test_list_returns_public_account_views_and_the_provider_index(client, signs, add_signed_in):
    add_signed_in("codex", identity="ops@example.test")
    response = client.get("/api/sign-in-accounts")
    assert response.status_code == 200
    body = response.json()
    assert {item["id"]: item["sharing"] for item in body["providers"]} == {
        "codex": "exclusive", "claude": "exclusive", "antigravity": "shared", "opencode": "shared"}
    (account,) = body["accounts"]
    assert {"id", "provider", "name", "identity", "identity_label", "primary", "removal_pending", "sharing",
            "sign_ins"} <= set(account)
    sign_in = account["sign_ins"][0]
    assert {"id", "name", "state", "detail", "eligible", "reason", "removal_pending", "account_hint", "login",
            "leases"} <= set(sign_in)
    _assert_no_secrets(response)


def test_list_filters_by_provider_and_refuses_an_unknown_one(client, signs):
    _card(signs, "claude")
    assert [item["provider"] for item in client.get("/api/sign-in-accounts?provider=claude").json()["accounts"]] == [
        "claude"]
    assert client.get("/api/sign-in-accounts?provider=codex").json()["accounts"] == []
    response = client.get("/api/sign-in-accounts?provider=bogus")
    assert response.status_code == 400
    assert response.json()["detail"] == "Unsupported Provider"


def test_create_returns_201_with_the_first_sign_in_and_refuses_bad_input(client):
    created = client.post("/api/sign-in-accounts", json={"provider": "codex", "name": "Ops"})
    assert created.status_code == 201
    assert created.json()["sign_ins"][0]["name"] == "Sign-in 1"
    assert client.post("/api/sign-in-accounts", json={"provider": "nope", "name": "x"}).status_code == 400
    blank = client.post("/api/sign-in-accounts", json={"provider": "codex", "name": ""})
    assert blank.status_code == 400
    assert blank.json()["detail"] == "Name must be 1 to 80 characters"


def test_rename_primary_and_remove_routes_return_account_views(client, signs):
    first, _ = _card(signs, "claude", "First")
    second, _ = _card(signs, "claude", "Second")
    renamed = client.patch(f"/api/sign-in-accounts/{first}", json={"name": "Renamed"})
    assert renamed.json()["name"] == "Renamed"
    promoted = client.post(f"/api/sign-in-accounts/{second}/primary").json()
    assert promoted["primary"] is True
    removed = client.delete(f"/api/sign-in-accounts/{second}").json()
    assert removed["removal_pending"] is True
    assert removed["sign_ins"] == []
    assert [item["id"] for item in client.get("/api/sign-in-accounts").json()["accounts"]] == [first]


def test_unknown_account_and_sign_in_ids_are_404_on_every_route(client):
    calls = [
        ("patch", "/api/sign-in-accounts/missing", {"name": "x"}),
        ("post", "/api/sign-in-accounts/missing/primary", None),
        ("delete", "/api/sign-in-accounts/missing", None),
        ("post", "/api/sign-in-accounts/missing/sign-ins", None),
        ("patch", "/api/sign-in-accounts/sign-ins/missing", {"name": "x"}),
        ("delete", "/api/sign-in-accounts/sign-ins/missing", None),
        ("post", "/api/sign-in-accounts/sign-ins/missing/login", None),
        ("get", "/api/sign-in-accounts/sign-ins/missing/login", None),
        ("post", "/api/sign-in-accounts/sign-ins/missing/login/code", {"code": "a#b"}),
        ("delete", "/api/sign-in-accounts/sign-ins/missing/login", None),
        ("put", "/api/sign-in-accounts/sign-ins/missing/credentials", {"key": "k"}),
        ("post", "/api/sign-in-accounts/sign-ins/missing/check", None),
        ("post", "/api/sign-in-accounts/sign-ins/missing/recover", None),
    ]
    for method, path, body in calls:
        response = client.request(method.upper(), path, json=body)
        assert response.status_code == 404, (method, path, response.text)
        assert response.json() == {"detail": "Not found"}


def test_add_sign_in_is_refused_with_409_for_shared_and_identity_less_cards(client, signs, add_signed_in):
    shared, _ = add_signed_in("antigravity", identity="google-subject-1")
    response = client.post(f"/api/sign-in-accounts/{shared['id']}/sign-ins")
    assert response.status_code == 409
    unidentified, _ = _card(signs, "codex", "Not yet signed in")
    response = client.post(f"/api/sign-in-accounts/{unidentified}/sign-ins")
    assert response.status_code == 409
    assert "Sign in to this account" in response.json()["detail"]
    codex, _ = add_signed_in("codex", identity="ops@example.test")
    added = client.post(f"/api/sign-in-accounts/{codex['id']}/sign-ins")
    assert added.status_code == 200
    assert [item["name"] for item in added.json()["sign_ins"]] == ["Sign-in 1", "Sign-in 2"]


def test_login_begin_dispatches_to_the_flow_and_returns_202(client, signs, flow):
    _, sign_in_id = _card(signs, "claude")
    response = client.post(f"/api/sign-in-accounts/sign-ins/{sign_in_id}/login")
    assert response.status_code == 202
    assert response.json()["status"] == "pending"
    assert response.json()["authorization_url"] == "https://claude.example/authorize"
    assert flow.calls == [("begin", sign_in_id)]
    _assert_no_secrets(response)


def test_login_begin_while_leased_is_a_409(client, signs):
    _, sign_in_id = _card(signs, "codex")
    signs.publish_login(sign_in_id, signs.begin_login(sign_in_id)["id"], SYNTHETIC_FILES["codex"], "ops@example.test")
    lease = signs.lease("codex", consumer_kind="modal_sandbox", consumer_label="sb", ttl_seconds=60)
    response = client.post(f"/api/sign-in-accounts/sign-ins/{sign_in_id}/login")
    assert response.status_code == 409
    assert response.json()["detail"] == "Sign-in is currently in use"
    lease.release()


def test_publish_through_a_fake_flow_keeps_secrets_out_of_every_response(client, signs, flow):
    account_id, sign_in_id = _card(signs, "claude")
    assert client.post(f"/api/sign-in-accounts/sign-ins/{sign_in_id}/login").status_code == 202
    polled = client.get(f"/api/sign-in-accounts/sign-ins/{sign_in_id}/login")
    assert polled.json()["attempt"]["status"] == "pending"
    rejected = client.post(f"/api/sign-in-accounts/sign-ins/{sign_in_id}/login/code", json={"code": "no-separator"})
    assert rejected.status_code == 400
    assert rejected.json()["detail"] == "Paste the code and state"
    done = client.post(f"/api/sign-in-accounts/sign-ins/{sign_in_id}/login/code", json={"code": "abc#state"})
    assert done.status_code == 200
    assert done.json()["attempt"]["status"] == "success"
    account = client.get("/api/sign-in-accounts").json()["accounts"][0]
    assert account["id"] == account_id
    assert account["identity"] == "route@example.test"
    assert account["sign_ins"][0]["state"] == "ready"
    assert ("code", sign_in_id) in flow.calls
    cancelled = client.delete(f"/api/sign-in-accounts/sign-ins/{sign_in_id}/login")
    assert cancelled.json()["attempt"]["status"] == "success"
    for response in (polled, rejected, done, cancelled):
        _assert_no_secrets(response)


def test_a_publish_that_breaks_the_identity_rule_is_a_409(client, signs):
    existing = signs.create_account("codex", "Existing")
    first_sign_in = existing["sign_ins"][0]["id"]
    signs.publish_login(first_sign_in, signs.begin_login(first_sign_in)["id"], SYNTHETIC_FILES["codex"],
                        "route@example.test")
    _, sign_in_id = _card(signs, "codex", "Newcomer")
    client.post(f"/api/sign-in-accounts/sign-ins/{sign_in_id}/login")
    response = client.post(f"/api/sign-in-accounts/sign-ins/{sign_in_id}/login/code", json={"code": "abc#state"})
    assert response.status_code == 409
    assert "already added" in response.json()["detail"]


def test_opencode_key_route_stores_a_masked_hint_and_refuses_other_providers(client, signs, flow):
    _, sign_in_id = _card(signs, "opencode", "OpenCode")
    stored = client.put(f"/api/sign-in-accounts/sign-ins/{sign_in_id}/credentials",
                        json={"key": "  synthetic-route-key-0007  "})
    assert stored.status_code == 200
    view = stored.json()["sign_ins"][0]
    assert view["state"] == "ready"
    assert view["account_hint"] == "0007"
    assert ("key", sign_in_id) in flow.calls
    _assert_no_secrets(stored)
    assert client.put(f"/api/sign-in-accounts/sign-ins/{sign_in_id}/credentials", json={"key": "   "}).json()[
        "detail"] == "Enter the OpenCode Go API key"
    _, codex_sign_in = _card(signs, "codex")
    refused = client.put(f"/api/sign-in-accounts/sign-ins/{codex_sign_in}/credentials", json={"key": "x"})
    assert refused.status_code == 400


def test_opencode_key_route_verifies_through_the_provider_flow_before_saving(signs):
    from sandbox.opencode import KeyRejected, OpenCodeFlow, Unavailable

    account_id, sign_in_id = _card(signs, "opencode", "OpenCode")
    state = {"outcome": KeyRejected("no"), "calls": []}

    def fetch(key):
        state["calls"].append(key)
        if isinstance(state["outcome"], Exception):
            raise state["outcome"]
        return state["outcome"]

    app = FastAPI()
    app.include_router(create_router(signs, flow_for=lambda provider: OpenCodeFlow(fetch=fetch)))
    client = TestClient(app)
    path = f"/api/sign-in-accounts/sign-ins/{sign_in_id}/credentials"

    refused = client.put(path, json={"key": "synthetic-refused-key-0001"})
    assert refused.status_code == 400
    assert signs.sign_in(sign_in_id)["state"] == "unsigned"

    state["outcome"] = Unavailable("down")
    unverified = client.put(path, json={"key": "synthetic-unverified-key-0002"})
    assert unverified.status_code == 409
    assert signs.sign_in(sign_in_id)["state"] == "unsigned"

    state["outcome"] = {"usage": {}}
    saved = client.put(path, json={"key": "synthetic-accepted-key-0003"})
    assert saved.status_code == 200
    assert saved.json()["id"] == account_id
    assert saved.json()["sign_ins"][0]["state"] == "ready"
    assert saved.json()["sign_ins"][0]["account_hint"] == "0003"
    assert state["calls"] == [
        "synthetic-refused-key-0001", "synthetic-unverified-key-0002", "synthetic-accepted-key-0003"]


def test_check_and_recover_routes(client, signs, flow):
    account_id, sign_in_id = _card(signs, "codex")
    signs.publish_login(sign_in_id, signs.begin_login(sign_in_id)["id"], SYNTHETIC_FILES["codex"], "ops@example.test")
    checked = client.post(f"/api/sign-in-accounts/sign-ins/{sign_in_id}/check")
    assert checked.status_code == 200
    assert checked.json()["id"] == account_id
    assert ("check", sign_in_id) in flow.calls
    not_held = client.post(f"/api/sign-in-accounts/sign-ins/{sign_in_id}/recover")
    assert not_held.status_code == 409
    lease = signs.lease("codex", consumer_kind="modal_sandbox", consumer_label="sb", ttl_seconds=60)
    lease.hold("stop unconfirmed")
    recovered = client.post(f"/api/sign-in-accounts/sign-ins/{sign_in_id}/recover")
    assert recovered.status_code == 200
    assert recovered.json()["sign_ins"][0]["state"] == "ready"


def test_eligibility_lists_every_sign_in_with_its_reason(client, signs, add_signed_in):
    _, sign_in_id = add_signed_in("codex", identity="ops@example.test")
    listed = client.get("/api/sign-ins/eligibility", params={"provider": "codex"})
    assert listed.status_code == 200
    assert listed.json()["sign_ins"][0]["eligible"] is True
    assert set(listed.json()["sign_ins"][0]) == {
        "id", "account_id", "name", "eligible", "reason", "state", "account_name", "account_reason",
    }
    assert listed.json()["sign_ins"][0]["account_name"] == "Work"
    lease = signs.lease("codex", consumer_kind="modal_sandbox", consumer_label="sb", ttl_seconds=60)
    busy = client.get("/api/sign-ins/eligibility", params={"provider": "codex"}).json()["sign_ins"][0]
    assert (busy["id"], busy["eligible"], busy["reason"]) == (sign_in_id, False, "all_in_use")
    lease.release()
    assert client.get("/api/sign-ins/eligibility", params={"provider": "bogus"}).status_code == 400
    assert client.get("/api/sign-ins/eligibility").status_code == 422


def test_a_provider_without_a_login_flow_is_a_400_not_a_crash(signs):
    def missing(provider):
        raise ValueError(f"{provider} has no sign-in login flow")

    app = FastAPI()
    app.include_router(create_router(signs, flow_for=missing))
    client = TestClient(app)
    _, sign_in_id = _card(signs, "claude")
    response = client.post(f"/api/sign-in-accounts/sign-ins/{sign_in_id}/login")
    assert response.status_code == 400
    assert response.json()["detail"] == "claude has no sign-in login flow"


def test_flow_registry_imports_a_provider_module_lazily_and_reads_its_flow(monkeypatch):
    module = types.ModuleType("fake_sign_in_login_module")
    module.FLOW = FakeFlow()
    monkeypatch.setitem(sys.modules, "fake_sign_in_login_module", module)
    monkeypatch.setitem(_flows.FLOW_MODULES, "codex", "fake_sign_in_login_module")
    assert _flows.flow_for("codex") is module.FLOW
    with pytest.raises(ValueError, match="Unsupported Provider"):
        _flows.flow_for("not-a-provider")


def test_the_process_service_is_built_over_the_default_factory_store(monkeypatch):
    from sandbox.apps._store import get_default_store
    from sandbox.sign_ins import sign_ins

    # The process service seeds from the operator's environment; a test must not inherit it.
    monkeypatch.delenv("ANTIGRAVITY_TOKENS", raising=False)
    monkeypatch.delenv("OPENCODE_GO_API_KEY", raising=False)
    service = sign_ins()
    assert service.database.path == get_default_store().database.path
    assert service.accounts() == []
