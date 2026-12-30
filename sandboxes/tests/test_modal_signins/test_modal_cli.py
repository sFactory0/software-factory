"""CLI Modal launches lease and stage through the Factory Backend without receiving credential blobs."""

from __future__ import annotations

import base64
import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import httpx
import modal
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sandbox._auth import check_authentication
from sandbox.apps._features import SandboxFeatures
from sandbox.core import LaunchRequest
from sandbox.modal_signins import ModalSignInsService, _routes
from sandbox.modal_signins._launch import modal_sign_ins_for_launch
from sandbox.modal_signins._transport import FactoryBackendTransport
from sandbox.sign_ins import SelectedAccountUnavailable
from modal_signins_support import FakeSandbox, Harness

pytestmark = pytest.mark.slow_sandbox

CONFIG = {"MODAL_SANDBOX_ENDPOINT_URL": "https://factory.example.test", "WEB_UI_USERNAME": "u", "WEB_UI_PASSWORD": "p"}
SECRETS = ("synthetic-access", "synthetic-refresh", "synthetic-claude")


def _service(h, sandbox):
    return ModalSignInsService(
        signs=h.signs, store=h.store,
        client_factory=lambda profile: f"client-{profile}",
        sandbox_factory=lambda sandbox_id, *, client: sandbox,
    )


def _client(h, sandbox, monkeypatch):
    return _client_from_service(_service(h, sandbox), monkeypatch)


def _client_from_service(service, monkeypatch):
    monkeypatch.setattr(_routes, "_service", lambda: service)
    app = FastAPI()
    app.include_router(_routes.create_router())
    app.dependency_overrides[check_authentication] = lambda: None
    return TestClient(app)


def test_the_routes_require_the_admin_authentication():
    router = _routes.create_router()
    assert all(
        any(dependency.call is check_authentication for dependency in route.dependant.dependencies)
        for route in router.routes
    )
    assert {route.path for route in router.routes if route.include_in_schema} == {
        "/api/sign-ins/sandbox/launch", "/api/sign-ins/sandbox/{token}/bind",
        "/api/sign-ins/sandbox/{token}/release", "/api/sign-ins/sandbox/terminate",
    }


def test_a_cli_launch_gets_lease_tokens_and_secret_free_plan_env_without_blobs(tmp_path, monkeypatch):
    h = Harness(tmp_path)
    accounts = [h.account_of(h.sign_in("codex", f"{name.lower()}@example.test", name))
                for name in ("Work", "Personal", "Third")]
    client = _client(h, FakeSandbox(), monkeypatch)

    response = client.post("/api/sign-ins/sandbox/launch", json={
        "sandbox_name": "sb-1", "app_name": "repo", "sign_ins": {"codex": accounts},
    })
    assert response.status_code == 200
    body = response.json()
    entries = body["providers"]
    assert [(entry["provider"], entry["account_name"], entry["primary"], entry["instance_id"]) for entry in entries] == [
        ("codex", "Work", True, "codex"), ("codex", "Personal", False, "codex-personal"),
        ("codex", "Third", False, "codex-third"), ("claude", None, False, None),
    ]
    assert all(entry["lease_token"] for entry in entries[:3])
    assert entries[3]["reason"] == "none_configured"
    assert body["env"]["CODEX_HOME"] == "/root/.codex-profile"
    assert body["env"]["FACTORY_PROVIDER_STAGE"] == "1"
    plan = json.loads(base64.b64decode(body["env"]["FACTORY_PROVIDER_PLAN_B64"]))
    assert plan["providers"]["codex"]["enabled"] is True
    assert plan["providers"]["claude"]["enabled"] is False
    assert plan["providers"]["claude"]["setup"] == "managed"
    assert not any(secret in response.text for secret in SECRETS)
    assert h.lease_rows() == 3


def test_a_refused_selected_account_is_a_409_sign_in_unavailable_body(tmp_path, monkeypatch):
    h = Harness(tmp_path)
    first = h.account_of(h.sign_in("codex", "a@example.test", "Work"))
    busy = h.account_of(h.sign_in("codex", "c@example.test", "Busy"))
    h.lease("codex", h.sign_in("codex", "b@example.test", "Personal"), ref="elsewhere")
    # Personal's Sign-in is held elsewhere; selecting the Busy account may still find no eligible Sign-in only when
    # every Sign-in on that account is leased. Hold its only Sign-in too.
    busy_sign_in = h.signs.lease("codex", consumer_kind="host_refresh", consumer_label="probe",
                                 account_id=busy, ttl_seconds=3600)
    _ = busy_sign_in
    client = _client(h, FakeSandbox(), monkeypatch)

    response = client.post("/api/sign-ins/sandbox/launch", json={
        "sandbox_name": "sb-1", "app_name": "repo", "sign_ins": {"codex": [first, busy]},
    })
    assert response.status_code == 409
    detail = response.json()["detail"]
    assert detail["code"] == "sign_in_unavailable"
    assert detail["reason"] == "all_in_use"
    assert not any(secret in response.text for secret in SECRETS)
    assert h.lease_rows() == 2
    assert next(row for row in h.signs.eligibility("codex") if row["account_name"] == "Work")["eligible"] is True


def test_bind_stages_every_selected_account_inside_the_created_sandbox_and_binds_its_leases(tmp_path, monkeypatch):
    h = Harness(tmp_path)
    accounts = [h.account_of(h.sign_in("codex", f"{name.lower()}@example.test", name))
                for name in ("Work", "Personal", "Third")]
    h.sign_in("claude", "claude@example.test")
    sandbox = FakeSandbox("sb-object")
    client = _client(h, sandbox, monkeypatch)
    launch = client.post("/api/sign-ins/sandbox/launch", json={
        "modal_profile": "work", "sandbox_name": "sb-1", "app_name": "repo",
        "sign_ins": {"codex": accounts, "claude": "automatic"},
    }).json()
    tokens = [entry["lease_token"] for entry in launch["providers"] if entry["lease_token"]]

    for index, token in enumerate(tokens):
        bound = client.post(f"/api/sign-ins/sandbox/{token}/bind", json={
            "sandbox_name": "sb-1", "sandbox_id": "sb-object", "modal_profile": "work",
            "stage_token": launch["env"]["FACTORY_PROVIDER_STAGE_TOKEN"],
            "provider_leases": launch["providers"],
        })
        assert bound.status_code == 200 and bound.json() == {"bound": True}
        if index == 0:
            assert sandbox.files["/root/.codex-profile/auth.json"][1] == 0o600
            assert sandbox.files["/root/.codex-profile-2/auth.json"][1] == 0o600
            assert sandbox.files["/root/.codex-profile-3/auth.json"][1] == 0o600
            assert sandbox.files["/root/.claude-profile/.claude.json"][1] == 0o600
            assert sandbox.files["/root/.factory-providers-ready"] == (
                launch["env"]["FACTORY_PROVIDER_STAGE_TOKEN"].encode(), 0o600
            )
    assert h.lease_rows() == 4
    with h.signs.database.read() as conn:
        refs = {row[0] for row in conn.execute("SELECT external_ref FROM sign_in_leases")}
    assert refs == {"sb-object"}
    features = h.store.get_sandbox_features("sb-object")
    assert len(features.provider_leases) == 4
    assert h.assert_no_working_copy_table() is None
    assert list(sandbox.files)  # staged inside the sandbox


def test_bind_on_a_restored_snapshot_waits_for_its_scrub_before_staging(tmp_path, monkeypatch):
    h = Harness(tmp_path)
    account = h.account_of(h.sign_in("codex", "a@example.test"))
    sandbox = FakeSandbox("sb-snap")
    service = _service(h, sandbox)
    launch = service.claim_for_cli({
        "sandbox_name": "sb-snap", "app_name": "repo", "sign_ins": {"codex": [account]},
    })
    token = launch["providers"][0]["lease_token"]
    stage_token = launch["env"]["FACTORY_PROVIDER_STAGE_TOKEN"]
    order = []
    from sandbox.modal_signins import _service as service_module

    original_stage = service_module.stage_credentials

    def wait(sandbox_arg, token_arg):
        order.append(("scrub", sandbox_arg.object_id, token_arg))

    def stage(sandbox_arg, accounts):
        order.append(("stage", sandbox_arg.object_id))
        return original_stage(sandbox_arg, accounts)

    monkeypatch.setattr(service_module, "wait_for_snapshot_scrub", wait)
    monkeypatch.setattr(service_module, "stage_credentials", stage)

    assert service.bind(token, {
        "sandbox_name": "sb-snap", "sandbox_id": "sb-object", "stage_token": stage_token,
        "from_snapshot": True, "provider_leases": launch["providers"],
    }) is True
    assert order == [("scrub", "sb-snap", stage_token), ("stage", "sb-snap")]
    assert sandbox.files["/root/.codex-profile/auth.json"][1] == 0o600


def test_backend_terminate_reads_back_saves_terminates_and_releases_its_leases(tmp_path, monkeypatch):
    h = Harness(tmp_path)
    sign_in_id = h.sign_in("codex", "a@example.test")
    lease = h.lease("codex", sign_in_id, ref="sb-term")
    sandbox = FakeSandbox("sb-term")
    rotated = b'{"tokens":{"access_token":"rotated","refresh_token":"rotated-r"}}'
    sandbox.files["/root/.codex-profile/auth.json"] = (rotated, 0o600)
    client = _client(h, sandbox, monkeypatch)

    response = client.post("/api/sign-ins/sandbox/terminate", json={"sandbox_id": "sb-term"})

    assert response.status_code == 200
    assert response.json() == {"handled": True, "providers": {"saved": ["codex"], "held": []}}
    assert sandbox.terminate_calls == [True]
    assert h.lease_rows() == 0
    fresh = h.lease("codex", None, label="check", ref="check")
    assert fresh.files["auth.json"] == rotated
    fresh.release()
    _ = lease


def test_backend_terminate_prefers_explicit_profile_over_stored_none(tmp_path, monkeypatch):
    h = Harness(tmp_path)
    sign_in_id = h.sign_in("codex", "a@example.test")
    h.lease("codex", sign_in_id, ref="sb-explicit")
    h.store.record_sandbox_features(SandboxFeatures(
        sandbox_id="sb-explicit", sandbox_name="sb-explicit", profile=None,
    ))
    sandbox = FakeSandbox("sb-explicit")
    rotated = b'{"tokens":{"access_token":"rotated","refresh_token":"rotated-r"}}'
    sandbox.files["/root/.codex-profile/auth.json"] = (rotated, 0o600)
    clients = []

    def client_factory(profile):
        clients.append(profile)
        return f"client-{profile}"

    def sandbox_factory(sandbox_id, *, client):
        if client != "client-explicit":
            raise modal.exception.NotFoundError("not in this workspace")
        return sandbox

    service = ModalSignInsService(
        signs=h.signs, store=h.store, client_factory=client_factory, sandbox_factory=sandbox_factory,
    )
    client = _client_from_service(service, monkeypatch)

    response = client.post("/api/sign-ins/sandbox/terminate", json={
        "sandbox_id": "sb-explicit", "modal_profile": "explicit",
    })

    assert response.status_code == 200
    assert response.json() == {"handled": True, "providers": {"saved": ["codex"], "held": []}}
    assert clients == ["explicit"]
    assert sandbox.terminate_calls == [True]
    assert h.lease_rows() == 0
    fresh = h.lease("codex", None, label="check", ref="check")
    assert fresh.files["auth.json"] == rotated
    fresh.release()


def test_backend_terminate_holds_and_errors_when_the_sandbox_cannot_be_attached(tmp_path, monkeypatch):
    h = Harness(tmp_path)
    sign_in_id = h.sign_in("codex", "a@example.test")
    h.lease("codex", sign_in_id, ref="sb-missing")

    def sandbox_factory(sandbox_id, *, client):
        raise modal.exception.NotFoundError("gone")

    service = ModalSignInsService(
        signs=h.signs, store=h.store, client_factory=lambda profile: None, sandbox_factory=sandbox_factory,
    )
    client = _client_from_service(service, monkeypatch)

    response = client.post("/api/sign-ins/sandbox/terminate", json={"sandbox_id": "sb-missing"})

    assert response.status_code == 409
    assert "could not be found" in response.json()["detail"]
    assert h.signs.sign_in(sign_in_id)["state"] == "unknown"
    assert h.lease_rows() == 1


def test_backend_terminate_returns_unhandled_when_it_owns_no_leases(tmp_path, monkeypatch):
    h = Harness(tmp_path)
    sandbox = FakeSandbox("sb-free")
    client = _client(h, sandbox, monkeypatch)

    response = client.post("/api/sign-ins/sandbox/terminate", json={"sandbox_id": "sb-free"})

    assert response.status_code == 200
    assert response.json() == {"handled": False, "providers": {"saved": [], "held": []}}
    assert sandbox.terminate_calls == []


def test_backend_terminate_holds_an_unreadable_lease_and_still_terminates(tmp_path, monkeypatch):
    h = Harness(tmp_path)
    sign_in_id = h.sign_in("codex", "a@example.test")
    h.lease("codex", sign_in_id, ref="sb-unreadable")
    sandbox = FakeSandbox("sb-unreadable")
    sandbox.read_errors.add("/root/.codex-profile/auth.json")
    client = _client(h, sandbox, monkeypatch)

    response = client.post("/api/sign-ins/sandbox/terminate", json={"sandbox_id": "sb-unreadable"})

    assert response.status_code == 200
    assert response.json() == {"handled": True, "providers": {"saved": [], "held": ["codex"]}}
    assert sandbox.terminate_calls == [True]
    assert h.signs.sign_in(sign_in_id)["state"] == "unknown"
    assert h.lease_rows() == 1


def test_backend_terminate_holds_every_lease_when_termination_is_unconfirmed(tmp_path, monkeypatch):
    h = Harness(tmp_path)
    sign_in_id = h.sign_in("codex", "a@example.test")
    h.lease("codex", sign_in_id, ref="sb-unconfirmed")
    sandbox = FakeSandbox("sb-unconfirmed")
    sandbox.unconfirmed = True
    client = _client(h, sandbox, monkeypatch)

    response = client.post("/api/sign-ins/sandbox/terminate", json={"sandbox_id": "sb-unconfirmed"})

    assert response.status_code == 409
    assert sandbox.terminate_calls == [True]
    assert h.signs.sign_in(sign_in_id)["state"] == "unknown"
    assert h.lease_rows() == 1


def test_backend_terminate_holds_the_lease_when_the_save_fails(tmp_path, monkeypatch):
    h = Harness(tmp_path)
    sign_in_id = h.sign_in("codex", "a@example.test")
    h.lease("codex", sign_in_id, ref="sb-unsaved")
    sandbox = FakeSandbox("sb-unsaved")
    sandbox.files["/root/.codex-profile/auth.json"] = (b'{"tokens":{"access_token":"new"}}', 0o600)
    monkeypatch.setattr("sandbox.sign_ins._lease.Lease.save", MagicMock(side_effect=RuntimeError("save failed")))
    client = _client(h, sandbox, monkeypatch)

    response = client.post("/api/sign-ins/sandbox/terminate", json={"sandbox_id": "sb-unsaved"})

    assert response.status_code == 200
    assert response.json() == {"handled": True, "providers": {"saved": [], "held": ["codex"]}}
    assert sandbox.terminate_calls == [True]
    assert h.signs.sign_in(sign_in_id)["state"] == "unknown"
    assert h.lease_rows() == 1


def test_release_of_a_bound_lease_saves_back_then_terminates_then_releases(tmp_path, monkeypatch):
    h = Harness(tmp_path)
    sign_in_id = h.sign_in("codex", "a@example.test")
    account = h.account_of(sign_in_id)
    sandbox = FakeSandbox("sb-object")
    client = _client(h, sandbox, monkeypatch)
    launch = client.post("/api/sign-ins/sandbox/launch", json={
        "sandbox_name": "sb-1", "app_name": "repo", "sign_ins": {"codex": [account]},
    }).json()
    token = launch["providers"][0]["lease_token"]
    client.post(f"/api/sign-ins/sandbox/{token}/bind", json={
        "sandbox_name": "sb-1", "sandbox_id": "sb-object", "modal_profile": "work",
        "stage_token": launch["env"]["FACTORY_PROVIDER_STAGE_TOKEN"],
        "provider_leases": launch["providers"],
    })
    rotated = b'{"tokens":{"access_token":"rotated","refresh_token":"rotated-r"}}'
    sandbox.files["/root/.codex-profile/auth.json"] = (rotated, 0o600)

    response = client.post(f"/api/sign-ins/sandbox/{token}/release", json={
        "sandbox_name": "sb-1", "modal_profile": "work",
    })
    assert response.json()["result"] == "collected"
    assert sandbox.terminate_calls == [True]
    assert h.lease_rows() == 0
    fresh = h.lease("codex", None, label="check", ref="check")
    # The saved copy is the rotated one: lex the stored credentials directly through a fresh lease.
    assert json.loads(fresh.files["auth.json"]) == json.loads(rotated)
    fresh.release()


def test_failed_launch_release_before_staging_releases_leases_and_removes_its_sandbox(tmp_path, monkeypatch):
    h = Harness(tmp_path)
    account = h.account_of(h.sign_in("codex", "a@example.test"))
    sandbox = FakeSandbox("sb-object")
    client = _client(h, sandbox, monkeypatch)
    launch = client.post("/api/sign-ins/sandbox/launch", json={
        "sandbox_name": "sb-1", "app_name": "repo", "sign_ins": {"codex": [account]},
    }).json()
    token = launch["providers"][0]["lease_token"]

    response = client.post(f"/api/sign-ins/sandbox/{token}/release", json={
        "sandbox_name": "sb-1", "sandbox_id": "sb-object", "modal_profile": "work",
    })
    assert response.json()["result"] == "collected"
    assert sandbox.terminate_calls == [True]
    assert h.lease_rows() == 0


def test_an_unreadable_bound_copy_holds_the_lease_and_the_sandbox_is_still_terminated(tmp_path, monkeypatch):
    h = Harness(tmp_path)
    sign_in_id = h.sign_in("codex", "a@example.test")
    account = h.account_of(sign_in_id)
    sandbox = FakeSandbox("sb-object")
    client = _client(h, sandbox, monkeypatch)
    launch = client.post("/api/sign-ins/sandbox/launch", json={
        "sandbox_name": "sb-1", "app_name": "repo", "sign_ins": {"codex": [account]},
    }).json()
    token = launch["providers"][0]["lease_token"]
    client.post(f"/api/sign-ins/sandbox/{token}/bind", json={
        "sandbox_name": "sb-1", "sandbox_id": "sb-object", "stage_token": launch["env"]["FACTORY_PROVIDER_STAGE_TOKEN"],
    })
    sandbox.read_errors.add("/root/.codex-profile/auth.json")

    response = client.post(f"/api/sign-ins/sandbox/{token}/release", json={"sandbox_name": "sb-1"})
    assert response.json()["result"] == "held"
    assert h.signs.sign_in(sign_in_id)["state"] == "unknown"
    assert sandbox.terminate_calls == [True]


def test_cli_transport_stays_https_basic_auth_and_maps_the_409_body(monkeypatch):
    with pytest.raises(RuntimeError):
        FactoryBackendTransport({"MODAL_SANDBOX_ENDPOINT_URL": "https://factory.example.test", "WEB_UI_USERNAME": "u"})
    with pytest.raises(RuntimeError):
        FactoryBackendTransport({"MODAL_SANDBOX_ENDPOINT_URL": "http://factory.example.test",
                                 "WEB_UI_USERNAME": "u", "WEB_UI_PASSWORD": "p"})
    assert FactoryBackendTransport({"MODAL_SANDBOX_ENDPOINT_URL": "https://factory.example.test/",
                                    "WEB_UI_USERNAME": "u", "WEB_UI_PASSWORD": "p"}).endpoint == "https://factory.example.test"

    class FakeResponse:
        status_code = 409

        def json(self):
            return {"detail": {"code": "sign_in_unavailable", "message": "unavailable", "provider": "codex",
                               "account_id": "acc-1", "account_name": "Work", "reason": "all_in_use"}}

    monkeypatch.setattr(httpx, "post", lambda *args, **kwargs: FakeResponse())
    with pytest.raises(SelectedAccountUnavailable) as stopped:
        FactoryBackendTransport(CONFIG).launch({"sandbox_name": "sb-1", "app_name": "repo", "sign_ins": {}})
    assert (stopped.value.provider, stopped.value.account_id, stopped.value.reason) == ("codex", "acc-1", "all_in_use")


def test_cli_remote_claims_are_staged_by_the_backend_and_never_enter_the_cli_env(tmp_path, monkeypatch):
    h = Harness(tmp_path)
    account = h.account_of(h.sign_in("codex", "a@example.test"))
    sandbox = FakeSandbox("sb-object")
    service = _service(h, sandbox)

    class Backend:
        def __init__(self, config):
            self.endpoint = "https://factory.example.test"

        def launch(self, body):
            return service.claim_for_cli(body)

        def bind(self, token, body):
            return {"bound": service.bind(token, body)}

        def release(self, token, body):
            return service.release(token, body)

    monkeypatch.setattr("sandbox.modal_signins._launch.FactoryBackendTransport", Backend)
    monkeypatch.setattr("sandbox.modal_signins._launch.is_in_process", lambda: False)
    request = SimpleNamespace(profile="work", sign_ins={"codex": [account]})
    env: dict[str, str] = {}
    logs: list[str] = []
    with modal_sign_ins_for_launch(CONFIG, request, None, logs.append, sandbox_name="sb-1", app_name="repo",
                                   in_process=False) as claims:
        claims.apply_env(env)
        assert env["CODEX_HOME"] == "/root/.codex-profile"
        assert not any(secret in json.dumps(env) for secret in SECRETS)
        claims.attach(sandbox)
    assert sandbox.files["/root/.codex-profile/auth.json"][1] == 0o600
    assert logs == [
        "Codex Sign-in: Sign-in 1",
        "Claude Sign-in: none (none_configured)",
        "Antigravity Sign-in: none (factory_host_only)",
        "OpenCode Sign-in: none (factory_host_only)",
    ]
    assert claims.report()[0]["instance_id"] == "codex"
    assert h.lease_rows() == 1


def test_cli_failed_launch_before_create_releases_its_unbound_leases(tmp_path, monkeypatch):
    h = Harness(tmp_path)
    account = h.account_of(h.sign_in("codex", "a@example.test"))
    service = _service(h, FakeSandbox())

    class Backend:
        def __init__(self, config):
            pass

        def launch(self, body):
            return service.claim_for_cli(body)

        def release(self, token, body):
            return service.release(token, body)

    monkeypatch.setattr("sandbox.modal_signins._launch.FactoryBackendTransport", Backend)
    request = SimpleNamespace(profile=None, sign_ins={"codex": [account]})
    with pytest.raises(RuntimeError):
        with modal_sign_ins_for_launch(CONFIG, request, None, lambda _: None, sandbox_name="sb-1", app_name="repo",
                                       in_process=False):
            raise RuntimeError("create failed")
    assert h.lease_rows() == 0
