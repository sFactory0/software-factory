"""Device login pacing, replacement, cancellation, and renewal failure boundaries."""

import base64
from concurrent.futures import ThreadPoolExecutor
import json

import httpx

from sandbox.apps import FactoryStateStore
from sandbox.t3_connect import begin_login, cancel_login, status
from sandbox.t3_connect import _state
from sandbox.t3_connect._protocol import ErrorCategory, ProtocolError, T3ConnectProtocol
from sandbox.t3_connect._worker import ConnectWorker
import pytest

pytestmark = pytest.mark.slow_sandbox


def token_body(subject="user-1", email="operator@example.test"):
    claims = base64.urlsafe_b64encode(json.dumps({"sub": subject, "email": email}).encode()).decode().rstrip("=")
    return {"access_token": "new-access-secret", "refresh_token": "new-refresh-secret",
            "expires_in": 3600, "id_token": f"header.{claims}.signature"}


def make_login(tmp_path, token_handler):
    db = FactoryStateStore(db_path=tmp_path / "factory.db")
    clock = [1_900_000_000.0]

    def handler(request):
        if request.url.path.endswith("/device_authorization"):
            return httpx.Response(200, json={"device_code": "private-device-code",
                "user_code": "PUBLIC-CODE", "verification_uri": "https://clerk.example/verify",
                "expires_in": 60, "interval": 1})
        return token_handler(request, db)

    protocol = T3ConnectProtocol(http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    worker = ConnectWorker(db, protocol, None, clock=lambda: clock[0])
    return db, clock, worker


def test_login_resumes_after_restart_and_obeys_persistent_slow_down(tmp_path):
    responses = [{"error": "authorization_pending"}, {"error": "slow_down"}, token_body()]

    def token(request, db):
        value = responses.pop(0)
        return httpx.Response(400 if "error" in value else 200, json=value)

    db, clock, worker = make_login(tmp_path, token)
    first = begin_login(db)
    assert begin_login(db)["attempt"]["id"] == first["attempt"]["id"]
    worker.step()
    assert status(db)["attempt"]["user_code"] == "PUBLIC-CODE"
    assert "private-device-code" not in str(status(db))
    clock[0] += 1
    worker.step()
    clock[0] += 1
    worker.step()
    assert _state.read(db).attempt.poll_interval == 6
    reopened = FactoryStateStore(db_path=db.db_path)
    resumed = ConnectWorker(reopened, worker.protocol, None, clock=lambda: clock[0])
    clock[0] += 5
    resumed.step()
    assert len(responses) == 1
    clock[0] += 1
    resumed.step()
    assert status(reopened)["status"] == "signed_in"
    assert status(reopened)["account"]["user_id"] == "user-1"
    assert status(reopened)["attempt"]["status"] == "success"
    assert "new-access-secret" not in str(status(reopened))
    assert db.db_path.stat().st_mode & 0o777 == 0o600


def test_cancelled_in_flight_login_cannot_replace_the_saved_account(tmp_path):
    def token(request, db):
        cancel_login(db)
        return httpx.Response(200, json=token_body())

    db, clock, worker = make_login(tmp_path, token)
    _state.modify(db, lambda state: state.model_copy(update={
        "account_user_id": "user-1", "access_token": "previous-access",
        "refresh_token": "previous-refresh", "token_expires_at": clock[0] + 3600}))
    begin_login(db)
    worker.step()
    clock[0] += 1
    worker.step()
    assert _state.read(db).access_token == "previous-access"
    assert status(db)["attempt"]["status"] == "cancelled"


def test_different_account_cannot_replace_existing_account_or_its_links(tmp_path):
    db, clock, worker = make_login(tmp_path, lambda request, db: httpx.Response(200, json=token_body("other-user")))
    _state.modify(db, lambda state: state.model_copy(update={
        "account_user_id": "user-1", "access_token": "previous-access",
        "refresh_token": "previous-refresh", "token_expires_at": clock[0] + 3600}))
    begin_login(db)
    worker.step()
    clock[0] += 1
    worker.step()
    assert status(db)["attempt"]["status"] == "error"
    assert _state.read(db).account_user_id == "user-1"
    assert _state.read(db).access_token == "previous-access"


def test_expired_device_attempt_does_not_poll_or_remove_existing_credentials(tmp_path):
    calls = []
    db, clock, worker = make_login(tmp_path, lambda request, db: calls.append(request))
    begin_login(db)
    worker.step()
    clock[0] += 61
    worker.step()
    assert status(db)["attempt"]["status"] == "expired"
    assert calls == []


def test_concurrent_login_requests_share_one_durable_attempt(tmp_path):
    db = FactoryStateStore(db_path=tmp_path / "factory.db")
    with ThreadPoolExecutor(max_workers=4) as pool:
        attempts = list(pool.map(lambda _: begin_login(db)["attempt"]["id"], range(8)))
    assert len(set(attempts)) == 1


def test_transient_refresh_failure_is_paced_and_does_not_require_relogin(tmp_path):
    db = FactoryStateStore(db_path=tmp_path / "factory.db")
    _state.modify(db, lambda state: state.model_copy(update={
        "account_user_id": "user-1", "refresh_token": "saved-refresh", "token_expires_at": 0}))
    clock, calls = [1_900_000_000.0], []

    class Protocol:
        def refresh_token(self, refresh):
            calls.append(refresh)
            raise ProtocolError(ErrorCategory.TRANSIENT, "refresh")

    worker = ConnectWorker(db, Protocol(), None, clock=lambda: clock[0])
    worker.step()
    worker.step()
    assert calls == ["saved-refresh"]
    assert not _state.read(db).reauth_required
    clock[0] += 3
    worker.step()
    assert len(calls) == 2
