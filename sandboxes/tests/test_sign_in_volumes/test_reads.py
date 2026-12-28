"""Sign-in reads settle finished sandboxes first, so their copies are not shown as in use; a failed settlement never
fails a read."""

from fastapi import FastAPI
from fastapi.testclient import TestClient

from sandbox.sign_in_volumes import _service, reconcile_on_read
from sandbox.sign_in_volumes._modal import FINISHED
from sandbox.sign_ins import create_router
import pytest

pytestmark = pytest.mark.slow_sandbox


def _client(h, before_read):
    app = FastAPI()
    app.include_router(create_router(h.signs, before_read=before_read))
    return TestClient(app)


def _finished_copy(h, launching):
    h.sign_in("codex", "a@example.test")
    with launching("sb-1") as launch:
        launch.copies.bind("sb-obj-1")
    h.modal.verdicts["sb-1"] = FINISHED


def test_the_accounts_read_settles_a_finished_copy_first(h, launching):
    _finished_copy(h, launching)
    accounts = _client(h, before_read=h.service.reconcile).get("/api/sign-in-accounts").json()["accounts"]
    sign_in = accounts[0]["sign_ins"][0]
    assert sign_in["leases"] == []
    assert sign_in["eligible"] is True


def test_without_the_hook_the_read_still_shows_the_copy_in_use(h, launching):
    _finished_copy(h, launching)
    accounts = _client(h, before_read=None).get("/api/sign-in-accounts").json()["accounts"]
    sign_in = accounts[0]["sign_ins"][0]
    assert [lease["kind"] for lease in sign_in["leases"]] == ["modal_sandbox"]
    assert sign_in["eligible"] is False


def test_the_eligibility_read_settles_too(h, launching):
    _finished_copy(h, launching)
    rows = _client(h, before_read=h.service.reconcile).get(
        "/api/sign-ins/eligibility", params={"provider": "codex"}).json()["sign_ins"]
    assert rows[0]["eligible"] is True


def test_reconcile_on_read_settles_the_default_service(h, launching, monkeypatch):
    _finished_copy(h, launching)
    monkeypatch.setattr(_service, "default_service", lambda: h.service)
    reconcile_on_read()
    assert h.service.status() == []


def test_a_failed_settlement_never_fails_the_read(h, monkeypatch):
    def broken():
        raise RuntimeError("Modal is unreachable")

    monkeypatch.setattr(_service, "default_service", broken)
    reconcile_on_read()  # must return normally
    response = _client(h, before_read=reconcile_on_read).get("/api/sign-in-accounts")
    assert response.status_code == 200
