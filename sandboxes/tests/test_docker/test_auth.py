"""The Docker device flow, Host-held refresh, PAT fallback, and disconnect; no request reaches the network."""

import base64
import json
from types import SimpleNamespace

import pytest

from sandbox.apps._store import FactoryStateStore
from sandbox.docker import _auth
from sandbox.docker._errors import DockerAuthError
from sandbox.host_config import HostConfig

DEVICE_CODE = "device-secret"
ACCESS = "docker-access-secret"
REFRESH = "docker-refresh-secret"
ROTATED = "docker-refresh-rotated"


def _jwt(claims: dict) -> str:
    payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    return f"header.{payload}."


class Clock:
    """A clock the test advances explicitly, so interval and expiry rules are deterministic."""

    def __init__(self, now: float = 1_000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class FakeDocker:
    """Scripted Docker OAuth endpoints; each call records its form."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, str]]] = []
        self.device = {
            "device_code": DEVICE_CODE,
            "user_code": "ABCD-EFGH",
            "verification_uri": "https://login.docker.com/activate",
            "verification_uri_complete": "https://login.docker.com/activate?user_code=ABCD-EFGH",
            "expires_in": 600,
            "interval": 5,
        }
        self.poll: tuple[int, dict] = (400, {"error": "authorization_pending"})
        self.refresh: tuple[int, dict] = (400, {"error": "invalid_grant"})
        self.pat: tuple[int, dict] = (200, {"access_token": "pat-access-secret", "expires_in": 3600})

    def __call__(self, url: str, form) -> tuple[int, dict]:
        self.calls.append((url, dict(form)))
        if url == _auth.DEVICE_CODE_URL:
            return 200, dict(self.device)
        if url == _auth.TOKEN_URL and form.get("grant_type") == _auth.DEVICE_GRANT:
            return self.poll
        if url == _auth.TOKEN_URL:
            return self.refresh
        if url == _auth.PAT_TOKEN_URL:
            return self.pat
        raise AssertionError(f"unexpected OAuth endpoint {url}")


@pytest.fixture(autouse=True)
def reset_pending():
    _auth.cancel_device_flow()
    yield
    _auth.cancel_device_flow()


@pytest.fixture
def fake() -> FakeDocker:
    return FakeDocker()


@pytest.fixture
def clock(monkeypatch) -> Clock:
    clock = Clock()
    monkeypatch.setattr(_auth, "time", SimpleNamespace(time=clock))
    return clock


@pytest.fixture
def config(tmp_path, monkeypatch) -> HostConfig:
    config = HostConfig(store=FactoryStateStore(tmp_path))
    monkeypatch.setattr(_auth, "_store", lambda: config)
    return config


@pytest.fixture
def verified(monkeypatch) -> list[str]:
    """The access tokens ``verify_connection`` asked Docker Cloud to accept."""
    tokens: list[str] = []

    class FakeClient:
        def __init__(self, token) -> None:
            self._token = token

        def list_sandboxes(self, *, page_size: int = 100) -> list:
            tokens.append(self._token())
            return []

    monkeypatch.setattr(_auth, "DockerClient", FakeClient)
    return tokens


def test_start_returns_the_public_code_and_never_the_device_code(clock, fake):
    view = _auth.start_device_flow(transport=fake)

    assert view["pending"]["user_code"] == "ABCD-EFGH"
    assert view["pending"]["verification_uri"] == "https://login.docker.com/activate"
    assert view["pending"]["expires_at"].endswith("Z")
    assert view["pending"]["interval"] == 5
    assert DEVICE_CODE not in json.dumps(view)


def test_a_pending_flow_returns_the_same_view_without_polling_docker(clock, fake):
    started = _auth.start_device_flow(transport=fake)

    assert _auth.poll_device_flow(transport=fake) == {**started, "status": "pending"}
    assert len(fake.calls) == 1


def test_an_approved_flow_verifies_and_saves_the_connection(clock, fake, config, verified):
    _auth.start_device_flow(transport=fake)
    fake.poll = (
        200,
        {"access_token": ACCESS, "refresh_token": REFRESH, "token_type": "bearer", "expires_in": 3600},
    )
    clock.advance(5)

    result = _auth.poll_device_flow(transport=fake)

    assert result["status"] == "connected" and result["connected"] is True
    assert verified == [ACCESS]
    saved = _auth.load_connection()
    assert (saved.access_token, saved.refresh_token) == (ACCESS, REFRESH)
    assert _auth.public_pending() == {"pending": None}
    assert ACCESS not in json.dumps(result) and REFRESH not in json.dumps(result)


def test_slow_down_widens_the_next_poll_interval(clock, fake):
    _auth.start_device_flow(transport=fake)
    clock.advance(5)
    fake.poll = (400, {"error": "slow_down"})

    assert _auth.poll_device_flow(transport=fake)["status"] == "pending"
    clock.advance(5)
    assert _auth.poll_device_flow(transport=fake)["status"] == "pending"
    assert len(fake.calls) == 2
    clock.advance(5)
    _auth.poll_device_flow(transport=fake)
    assert len(fake.calls) == 3


@pytest.mark.parametrize("error", ["access_denied", "expired_token"])
def test_a_refused_flow_clears_the_pending_state_and_saves_nothing(clock, fake, config, error):
    _auth.start_device_flow(transport=fake)
    clock.advance(5)
    fake.poll = (400, {"error": error})

    with pytest.raises(DockerAuthError, match="denied"):
        _auth.poll_device_flow(transport=fake)

    assert _auth.public_pending() == {"pending": None}
    assert _auth.connection_status()["connected"] is False


def test_an_expired_pending_flow_is_cleared_before_polling(clock, fake):
    _auth.start_device_flow(transport=fake)
    clock.advance(600)

    with pytest.raises(TimeoutError):
        _auth.poll_device_flow(transport=fake)

    assert _auth.public_pending() == {"pending": None}


def test_poll_without_a_flow_is_not_found(fake):
    with pytest.raises(KeyError):
        _auth.poll_device_flow(transport=fake)


def test_the_token_source_refreshes_an_expiring_connection_and_saves_it(clock, fake, config):
    _auth.save_connection(_auth.DockerConnection("operator", "old-access", REFRESH, clock.now + 30))
    fake.refresh = (
        200,
        {"access_token": ACCESS, "refresh_token": ROTATED, "token_type": "bearer", "expires_in": 3600},
    )

    source = _auth.DockerTokenSource(transport=fake, clock=clock)
    assert source() == ACCESS

    saved = _auth.load_connection()
    assert (saved.access_token, saved.refresh_token) == (ACCESS, ROTATED)
    assert fake.calls[0][1]["grant_type"] == "refresh_token"
    assert fake.calls[0][1]["refresh_token"] == REFRESH
    calls = len(fake.calls)
    assert source() == ACCESS and len(fake.calls) == calls


def test_the_account_name_comes_from_the_namespaced_docker_hub_claim():
    token = _jwt({"sub": "auth0|1", "https://hub.docker.com": {"username": "youngmahesh"}})

    assert _auth._account_name(token) == "youngmahesh"


def test_a_saved_placeholder_account_is_read_from_its_session_token(clock, config):
    token = _jwt({"https://hub.docker.com": {"username": "youngmahesh"}})
    _auth.save_connection(_auth.DockerConnection("Docker account", token, REFRESH, clock.now + 3600))

    assert _auth.load_connection().account == "youngmahesh"


def test_a_refresh_takes_the_account_from_the_refreshed_session(clock, fake):
    connection = _auth.DockerConnection("Docker account", "old-access", REFRESH, clock.now + 30)
    fake.refresh = (
        200,
        {
            "access_token": _jwt({"https://hub.docker.com": {"username": "youngmahesh"}}),
            "refresh_token": ROTATED,
            "token_type": "bearer",
            "expires_in": 3600,
        },
    )

    assert _auth.refresh_connection(connection, transport=fake).account == "youngmahesh"


def test_a_refresh_keeps_the_stored_registry_token(clock, fake):
    connection = _auth.DockerConnection(
        "operator", "old-access", REFRESH, clock.now + 30, registry_token="dckr_pat_secret"
    )
    fake.refresh = (
        200,
        {"access_token": "new-access", "refresh_token": ROTATED, "token_type": "bearer", "expires_in": 3600},
    )

    assert _auth.refresh_connection(connection, transport=fake).registry_token == "dckr_pat_secret"


def test_a_rejected_refresh_needs_a_new_browser_sign_in(clock, fake):
    connection = _auth.DockerConnection("operator", "old-access", REFRESH, clock.now + 30)
    fake.refresh = (400, {"error": "invalid_grant"})

    with pytest.raises(DockerAuthError, match="rejected") as caught:
        _auth.refresh_connection(connection, transport=fake)

    assert REFRESH not in str(caught.value)


def test_the_pat_is_only_a_fallback_for_a_missing_connection(monkeypatch, clock, fake, config):
    monkeypatch.setenv("DOCKER_ID", "operator")
    monkeypatch.setenv("DOCKER_PAT", "pat-secret")

    assert _auth.DockerTokenSource(transport=fake, clock=clock)() == "pat-access-secret"
    assert fake.calls[-1] == (_auth.PAT_TOKEN_URL, {"identifier": "operator", "secret": "pat-secret"})

    _auth.save_connection(_auth.DockerConnection("operator", "browser-access", REFRESH, clock.now + 3600))
    assert _auth.DockerTokenSource(transport=fake, clock=clock)() == "browser-access"
    assert [url for url, _ in fake.calls].count(_auth.PAT_TOKEN_URL) == 1


def test_a_missing_connection_needs_a_browser_sign_in(fake, clock, config, monkeypatch):
    monkeypatch.delenv("DOCKER_ID", raising=False)
    monkeypatch.delenv("DOCKER_PAT", raising=False)

    with pytest.raises(DockerAuthError, match="No Docker Connection"):
        _auth.DockerTokenSource(transport=fake, clock=clock)()


def test_disconnect_removes_the_saved_connection(clock, config):
    _auth.save_connection(_auth.DockerConnection("operator", ACCESS, REFRESH, clock.now + 3600))
    assert _auth.connection_status()["connected"] is True

    _auth.clear_connection()

    assert _auth.load_connection() is None
    assert _auth.connection_status() == {"connected": False, "account": None, "expires_at": None, "scope": None}


def _login_client(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from sandbox.docker import _login_routes

    app = FastAPI()
    app.include_router(_login_routes.router)
    return TestClient(app), _login_routes


def test_the_docker_login_routes_expose_only_the_public_pending_view(monkeypatch):
    pending = {
        "user_code": "ABCD-EFGH",
        "verification_uri": "https://login.docker.com/activate",
        "verification_uri_complete": None,
        "expires_at": "2026-12-14T12:00:00Z",
        "interval": 5,
    }
    monkeypatch.setattr(_auth, "connection_status", lambda: {
        "connected": False, "account": None, "expires_at": None, "scope": None,
    })
    monkeypatch.setattr(_auth, "public_pending", lambda: {"pending": pending})
    monkeypatch.setattr(_auth, "start_device_flow", lambda: {"pending": pending})
    client, _ = _login_client(monkeypatch)

    body = client.get("/api/docker-login").json()
    assert body["pending"] == pending
    assert "device_code" not in json.dumps(body)
    started = client.post("/api/docker-login").json()
    assert started["pending"] == pending
    assert started["connection"]["connected"] is False


def test_the_poll_route_maps_terminal_sign_in_failures_to_fixed_statuses(monkeypatch):
    monkeypatch.setattr(_auth, "poll_device_flow", lambda: {"pending": None, "status": "connected"})
    client, _ = _login_client(monkeypatch)
    assert client.post("/api/docker-login/poll").json()["status"] == "connected"

    for error, status in ((KeyError("none"), 404), (TimeoutError("expired"), 410),
                          (DockerAuthError("denied"), 403)):
        def fail(error=error):
            raise error
        monkeypatch.setattr(_auth, "poll_device_flow", fail)
        response = client.post("/api/docker-login/poll")
        assert response.status_code == status
        assert DEVICE_CODE not in response.text


def test_disconnect_clears_the_connection_and_the_pending_flow(monkeypatch):
    calls = {"cleared": 0, "cancelled": 0}
    monkeypatch.setattr(_auth, "connection_status", lambda: {
        "connected": False, "account": None, "expires_at": None, "scope": None,
    })
    monkeypatch.setattr(_auth, "clear_connection", lambda: calls.__setitem__("cleared", calls["cleared"] + 1))
    monkeypatch.setattr(_auth, "cancel_device_flow", lambda: calls.__setitem__("cancelled", calls["cancelled"] + 1))
    client, _ = _login_client(monkeypatch)

    assert client.delete("/api/docker-login").json()["connection"]["connected"] is False
    assert calls == {"cleared": 1, "cancelled": 1}
