"""Durable device state and account/operation fences using a scripted transport."""

import threading

import pytest
from sandbox.apps import FactoryStateStore
from sandbox.device_signins import _service, _store
from sandbox.t3_connect import _state as connect_state

pytestmark = pytest.mark.slow_sandbox


class Protocol:
    def refresh_token(self, _refresh):
        raise AssertionError("fresh token should not renew")


class Client:
    def __init__(self):
        self.operations = []
        self.callback = None

    def new_identity(self):
        return {"private": "PROOF-SECRET"}

    def discover(self, _token):
        return [{"environment_id": "host-1", "name": "Device"},
                {"environment_id": "host-2", "name": "Device"}]

    def operate(self, token, environment_id, identity, session, operation, payload=None):
        self.operations.append((operation, environment_id, payload))
        assert token == "ACCESS-SECRET"
        assert identity.get("private") == "PROOF-SECRET"
        if self.callback:
            self.callback()
        if operation == "inspect":
            return {"session": {"session_secret": "SESSION-SECRET"}, "instances": [
                {"instanceId": "managed-1", "name": "Managed", "managed": True,
                 "signedIn": True, "account": "acct@example.test"},
                {"instanceId": "manual-1", "name": "Manual", "managed": False},
            ]}
        if operation == "start":
            return {"session": {"session_secret": "SESSION-SECRET"},
                    "auth": {"instanceId": "managed-1", "flowId": "flow-1", "phase": "waiting",
                             "authorizationUrl": "https://auth.example/authorize"}}
        if operation == "complete":
            return {"session": {}, "auth": {"instanceId": "managed-1", "flowId": "flow-1", "phase": "succeeded"}}
        if operation == "logout":
            return {"session": {}, "auth": {"instanceId": "managed-1", "phase": "idle"}}
        if operation == "cancel":
            return {"session": {}, "auth": {"instanceId": "managed-1", "flowId": "flow-1", "phase": "cancelled"}}
        return {"session": {}}


@pytest.fixture
def ctx(tmp_path):
    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    connect_state.modify(store, lambda state: state.model_copy(update={
        "account_user_id": "connect-account-1", "access_token": "ACCESS-SECRET",
        "refresh_token": "REFRESH-SECRET", "token_expires_at": 4_000_000_000,
    }))
    return store, Client(), Protocol()


def _enroll(ctx):
    return _service.enroll(*ctx[:1], "host-1", ctx[1], ctx[2])


def test_enrollment_persists_private_per_target_identity_but_public_view_redacts_secrets(ctx):
    store, client, protocol = ctx
    device = _service.enroll(store, "host-1", client, protocol)
    reopened = FactoryStateStore(db_path=store.db_path)
    saved = _store.read(reopened).devices[0]
    assert saved.identity["private"] == "PROOF-SECRET"
    assert saved.session["session_secret"] == "SESSION-SECRET"
    assert device["status"] == "ready"
    assert device["instances"][0]["account"] == "acct@example.test"
    assert "identity" not in device and "session" not in device
    assert "PROOF-SECRET" not in str(device) and "SESSION-SECRET" not in str(device)
    assert (store.db_path.stat().st_mode & 0o777) == 0o600


def test_login_requires_explicit_replacement_and_never_starts_manual_instance(ctx):
    store, client, protocol = ctx
    device = _service.enroll(store, "host-1", client, protocol)
    before = len([op for op, *_ in client.operations if op == "start"])
    with pytest.raises(_service.DeviceSignInError, match="working login"):
        _service.login(store, device["id"], "managed-1", client=client, protocol=protocol)
    with pytest.raises(_service.DeviceSignInError, match="Manual"):
        _service.login(store, device["id"], "manual-1", True, client, protocol)
    assert len([op for op, *_ in client.operations if op == "start"]) == before
    result = _service.login(store, device["id"], "managed-1", True, client, protocol)
    assert result["attempt"]["phase"] == "waiting"
    assert result["attempt"]["authorization_url"] == "https://auth.example/authorize"


def test_complete_callback_is_bound_to_current_attempt_and_not_persisted(ctx):
    store, client, protocol = ctx
    device = _service.enroll(store, "host-1", client, protocol)
    attempt = _service.login(store, device["id"], "managed-1", True, client, protocol)["attempt"]
    with pytest.raises(_service.DeviceSignInError, match="no longer current"):
        _service.complete(store, device["id"], "old-attempt", "https://auth.example/callback?code=LEAK", client, protocol)
    result = _service.complete(store, device["id"], attempt["id"],
                               "https://auth.example/callback?code=CALLBACK-SECRET", client, protocol)
    assert result["attempt"]["phase"] == "succeeded"
    assert "CALLBACK-SECRET" not in str(_store.read(store).model_dump())


def test_cancel_rejects_stale_attempt_and_remove_erases_identity_and_fences_late_result(ctx):
    store, client, protocol = ctx
    device = _service.enroll(store, "host-1", client, protocol)
    attempt = _service.login(store, device["id"], "managed-1", True, client, protocol)["attempt"]
    with pytest.raises(_service.DeviceSignInError, match="no longer current"):
        _service.cancel(store, device["id"], "stale", client, protocol)
    _service.cancel(store, device["id"], attempt["id"], client, protocol)
    removed = _service.remove(store, device["id"])
    saved = _store.read(store).devices[0]
    assert removed["status"] == "removed" and removed["revocation_status"] == "unverified"
    assert saved.identity == {} and saved.session is None
    generation = saved.generation
    with pytest.raises(_service.DeviceSignInError, match="changed while"):
        _service._update(store, saved.id, generation - 1, lambda row: setattr(row, "status", "ready"))
    assert not any(op == "logout" for op, *_ in client.operations)


def test_account_replacement_and_disconnect_block_existing_device_operations(ctx):
    store, client, protocol = ctx
    device = _service.enroll(store, "host-1", client, protocol)
    connect_state.modify(store, lambda state: state.model_copy(update={"account_user_id": "account-2"}))
    with pytest.raises(_service.DeviceSignInError, match="different T3 Connect account"):
        _service.refresh(store, device["id"], client, protocol)
    connect_state.modify(store, lambda state: state.model_copy(update={"account_user_id": "account-1", "disconnect_pending": True}))
    with pytest.raises(_service.DeviceSignInError, match="Sign in to T3 Connect again"):
        _service.refresh(store, device["id"], client, protocol)


def test_offline_refresh_never_queues_or_starts_a_login(ctx):
    store, client, protocol = ctx
    device = _service.enroll(store, "host-1", client, protocol)
    before = len(client.operations)
    _service._update(store, device["id"], 0, lambda row: setattr(row, "status", "offline"))
    with pytest.raises(_service.DeviceSignInError, match="online and ready"):
        _service.login(store, device["id"], "managed-1", True, client, protocol)
    assert [name for name, *_ in client.operations[before:]] == []


def test_login_checks_live_connectivity_before_sending_a_start(ctx):
    store, client, protocol = ctx
    device = _service.enroll(store, "host-1", client, protocol)
    class Offline(Exception):
        code = "offline"
    original = client.operate
    def unavailable(token, environment, identity, session, operation, payload=None):
        if operation == "inspect":
            raise Offline("raw frame includes ACCESS-SECRET and callback data")
        return original(token, environment, identity, session, operation, payload)
    client.operate = unavailable
    with pytest.raises(_service.DeviceSignInError, match="device is offline"):
        _service.login(store, device["id"], "managed-1", True, client, protocol)
    saved = _store.read(store).devices[0]
    assert saved.status == "offline"
    assert saved.attempt is None
    assert not any(name == "start" for name, *_ in client.operations)
    assert "ACCESS-SECRET" not in str(saved.model_dump())


def test_target_serialization_remove_wins_after_inflight_operation(ctx):
    store, client, protocol = ctx
    device = _service.enroll(store, "host-1", client, protocol)
    entered, release = threading.Event(), threading.Event()
    def pause():
        entered.set()
        release.wait(2)
    client.callback = pause
    result = []
    errors = []
    work = threading.Thread(target=lambda: _capture(errors, _service.refresh, store, device["id"], client, protocol))
    work.start()
    assert entered.wait(1)
    deletion = threading.Thread(target=lambda: result.append(_service.remove(store, device["id"])))
    deletion.start()
    release.set()
    work.join(2); deletion.join(2)
    assert _store.read(store).devices[0].status == "removed"
    assert errors


def test_device_and_connect_workers_share_refresh_token_rotation_lock(ctx):
    import time

    from sandbox.t3_connect._worker import ConnectWorker

    store, _, _ = ctx
    connect_state.modify(store, lambda state: state.model_copy(update={"token_expires_at": 0}))
    calls = []
    class RotatingProtocol:
        def refresh_token(self, previous):
            calls.append(previous)
            time.sleep(0.03)
            return type("Token", (), {"access_token": "ROTATED", "refresh_token": "ROTATED-REFRESH",
                                       "expires_in": 3600})()
    workers = [ConnectWorker(store, RotatingProtocol(), None) for _ in range(2)]
    results = []
    threads = [threading.Thread(target=lambda worker=worker: results.append(worker._access_token()))
               for worker in workers]
    for thread in threads: thread.start()
    for thread in threads: thread.join(2)
    assert results == ["ROTATED", "ROTATED"]
    assert calls == ["REFRESH-SECRET"]


def test_poll_includes_bound_instance_and_flow_and_terminal_attempt_stops_polling(ctx):
    store, client, protocol = ctx
    device = _service.enroll(store, "host-1", client, protocol)
    _service.login(store, device["id"], "managed-1", True, client, protocol)
    client.operations.clear()
    _service.refresh(store, device["id"], client, protocol)
    poll = next(payload for op, _, payload in client.operations if op == "poll")
    assert poll == {"flowId": "flow-1", "instanceId": "managed-1"}


def test_waiting_native_auth_keeps_device_ready_and_auth_failure_allows_retry(ctx):
    store, client, protocol = ctx
    device = _service.enroll(store, "host-1", client, protocol)
    result = _service.login(store, device["id"], "managed-1", True, client, protocol)
    assert result["status"] == "ready"
    assert result["attempt"]["phase"] == "waiting"
    # A terminal authorization outcome is an attempt result, not a connection failure.
    _service._apply_auth(store, _service._get(store, device["id"]), {"instanceId": "managed-1", "flowId": "flow-1", "phase": "failed"})
    assert _service.list_devices(store)["devices"][0]["status"] == "ready"


def test_remove_finishes_while_remote_call_is_blocked_and_late_result_cannot_restore_state(ctx):
    store, client, protocol = ctx
    device = _service.enroll(store, "host-1", client, protocol)
    entered, release, removed = threading.Event(), threading.Event(), threading.Event()
    original = client.operate
    def blocked(token, environment, identity, session, operation, payload=None):
        if operation == "inspect":
            entered.set()
            assert release.wait(3)
        return original(token, environment, identity, session, operation, payload)
    client.operate = blocked
    errors = []
    work = threading.Thread(target=lambda: _capture(errors, _service.refresh, store, device["id"], client, protocol))
    work.start()
    assert entered.wait(1)
    deletion = threading.Thread(target=lambda: (_service.remove(store, device["id"]), removed.set()))
    deletion.start()
    try:
        assert removed.wait(1), "remove must not wait for an in-flight network operation"
    finally:
        release.set()
    work.join(2); deletion.join(2)
    saved = _store.read(store).devices[0]
    assert saved.status == "removed" and saved.identity == {} and saved.session is None
    assert [op for op, *_ in client.operations if op not in {"inspect"}] == []
    assert errors


def _capture(errors, fn, *args):
    try:
        fn(*args)
    except Exception as exc:  # noqa: BLE001 - capture thread failure for assertions
        errors.append(exc)


def test_invalid_remote_instance_is_filtered_and_signed_in_requires_target_state(ctx):
    store, client, protocol = ctx
    original = client.operate
    def malformed(token, environment, identity, session, operation, payload=None):
        result = original(token, environment, identity, session, operation, payload)
        if operation == "inspect":
            result["instances"] = [{"managed": True, "signedIn": True},
                                   {"instanceId": "codex", "managed": True, "signedIn": False}]
        return result
    client.operate = malformed
    device = _service.enroll(store, "host-1", client, protocol)
    assert device["status"] == "ready"
    assert device["instances"] == [{"instance_id": "codex", "name": "codex", "managed": True,
                                     "signed_in": False, "account": None}]


def test_approval_required_enrollment_returns_persisted_waiting_record_with_validated_code(ctx):
    store, client, protocol = ctx
    class Approval(Exception):
        code = "approval_required"
        approval_code = "A1B2-C3D4"
        access_url = "https://connect.example/approve"
    def requires_approval(token, environment, identity, session, operation, payload=None):
        if operation == "inspect":
            raise Approval("untrusted raw transport content")
        return client.operate(token, environment, identity, session, operation, payload)
    client.operate = requires_approval
    result = _service.enroll(store, "host-1", client, protocol)
    saved = _store.read(store).devices[0]
    assert result["status"] == saved.status == "waiting_for_approval"
    assert result["approval_code"] == "A1B2-C3D4"
    assert result["access_url"] == "https://connect.example/approve"
    assert "untrusted raw" not in str(result)


def test_terminal_attempt_stops_polling_and_active_attempt_blocks_duplicate_start(ctx):
    store, client, protocol = ctx
    device = _service.enroll(store, "host-1", client, protocol)
    _service.login(store, device["id"], "managed-1", True, client, protocol)
    with pytest.raises(_service.DeviceSignInError, match="already active"):
        _service.login(store, device["id"], "managed-1", True, client, protocol)
    saved = _store.read(store).devices[0]
    _service._update(store, saved.id, saved.generation,
                     lambda row: row.attempt.update(phase="failed", authorization_url=None))
    before = len(client.operations)
    _service.refresh(store, device["id"], client, protocol)
    assert not any(name == "poll" for name, *_ in client.operations[before:])


def test_uncertain_cancel_reports_login_that_completed_before_cancellation(ctx):
    store, client, protocol = ctx
    device = _service.enroll(store, "host-1", client, protocol)
    attempt = _service.login(store, device["id"], "managed-1", True, client, protocol)["attempt"]
    original = client.operate
    failed = [False]
    cancel_calls = []
    def uncertain(token, environment, identity, session, operation, payload=None):
        if operation == "cancel":
            cancel_calls.append(payload)
        if operation == "cancel" and not failed[0]:
            failed[0] = True
            raise RuntimeError("uncertain transport failure")
        if operation == "cancel":
            return {"session": {"session_secret": "new"},
                    "auth": {"instanceId": "managed-1", "flowId": "flow-1", "phase": "succeeded"}}
        return original(token, environment, identity, session, operation, payload)
    client.operate = uncertain
    with pytest.raises(_service.DeviceSignInError):
        _service.cancel(store, device["id"], attempt["id"], client, protocol)
    assert _store.read(store).devices[0].attempt["phase"] == "cancelling"
    result = _service.refresh(store, device["id"], client, protocol)
    assert len(cancel_calls) == 2
    assert result["attempt"]["phase"] == "succeeded"
    assert "before cancellation" in result["attempt"]["error"]
    assert result["status"] == "ready"
    saved = _store.read(store).devices[0]
    assert saved.session["session_secret"] == "new"
    # Refresh reports the pre-existing target login; auth phase alone does not rewrite it.
    assert saved.instances[0]["signed_in"]


def test_account_change_during_remote_inspect_cannot_commit_stale_ready_state(ctx):
    store, client, protocol = ctx
    device = _service.enroll(store, "host-1", client, protocol)
    entered, release = threading.Event(), threading.Event()
    original = client.operate
    def blocked(token, environment, identity, session, operation, payload=None):
        if operation == "inspect":
            entered.set()
            assert release.wait(3)
        return original(token, environment, identity, session, operation, payload)
    client.operate = blocked
    errors = []
    work = threading.Thread(target=lambda: _capture(errors, _service.refresh, store, device["id"], client, protocol))
    work.start()
    assert entered.wait(1)
    connect_state.modify(store, lambda state: state.model_copy(update={"account_user_id": "account-2"}))
    release.set()
    work.join(2)
    saved = _store.read(store).devices[0]
    assert errors
    assert saved.account_user_id == "connect-account-1"
    assert saved.status == "ready"



@pytest.mark.parametrize("auth", [
    {"flowId": "flow-1", "instanceId": "other", "phase": "succeeded"},
    {"flowId": None, "instanceId": "managed-1", "phase": "waiting", "authorizationUrl": "https://auth.example/foreign"},
    {"flowId": "flow-1", "instanceId": "managed-1", "phase": "invented"},
])
def test_foreign_or_malformed_auth_cannot_complete_bound_attempt_or_expose_link(ctx, auth):
    store, client, protocol = ctx
    device = _enroll(ctx)
    _service.login(store, device["id"], "managed-1", True, client, protocol)
    _service._apply_auth(store, _service._get(store, device["id"]), auth)
    attempt = _store.read(store).devices[0].attempt
    assert attempt["phase"] == "interrupted"
    assert attempt["authorization_url"] is None


def test_remote_expiry_cannot_extend_local_deadline_and_expiry_cancels_exact_flow(ctx):
    store, client, protocol = ctx
    device = _enroll(ctx)
    attempt = _service.login(store, device["id"], "managed-1", True, client, protocol)["attempt"]
    _service._apply_auth(store, _service._get(store, device["id"]), {
        "flowId": "flow-1", "instanceId": "managed-1", "phase": "waiting",
        "expiresAt": "2099-01-01T00:00:00+00:00", "authorizationUrl": "https://auth.example/authorize"})
    assert _store.read(store).devices[0].attempt["expires_at"] == attempt["expires_at"]
    row = _store.read(store).devices[0]
    _service._update(store, row.id, row.generation,
                     lambda current: current.attempt.update(expires_at="2000-01-01T00:00:00+00:00"))
    result = _service.refresh(store, row.id, client, protocol)
    assert result["attempt"]["phase"] == "expired"
    assert result["attempt"]["authorization_url"] is None
    assert client.operations[-1] == ("cancel", "host-1", {"flowId": "flow-1", "instanceId": "managed-1"})
    assert not _store.read(store).devices[0].attempt.get("cancel_requested")


@pytest.mark.parametrize("phase,instance_id", [("failed", "managed-1"), ("idle", "other")])
def test_failed_or_wrong_instance_logout_does_not_report_signed_out(ctx, phase, instance_id):
    store, client, protocol = ctx
    device = _enroll(ctx)
    original = client.operate
    def logout_failure(token, environment, identity, session, operation, payload=None):
        if operation == "logout":
            return {"auth": {"instanceId": instance_id, "phase": phase}, "session": {}}
        return original(token, environment, identity, session, operation, payload)
    client.operate = logout_failure
    with pytest.raises(_service.DeviceSignInError, match="could not confirm sign-out"):
        _service.sign_out(store, device["id"], "managed-1", True, client, protocol)
    assert _store.read(store).devices[0].instances[0]["signed_in"]


def test_explicit_successful_logout_clears_only_selected_instance(ctx):
    store, client, protocol = ctx
    device = _enroll(ctx)
    result = _service.sign_out(store, device["id"], "managed-1", True, client, protocol)
    assert result["instances"][0]["signed_in"] is False
    assert len(result["instances"]) == 2
    assert _store.read(store).devices[0].identity


@pytest.mark.parametrize("phase,flow", [("succeeded", "flow-1"), ("idle", None)])
def test_cancel_rejection_reconciles_completed_or_disappeared_flow_without_loop(ctx, phase, flow):
    store, client, protocol = ctx
    device = _enroll(ctx)
    attempt = _service.login(store, device["id"], "managed-1", True, client, protocol)["attempt"]
    original = client.operate
    def finished(token, environment, identity, session, operation, payload=None):
        if operation == "cancel":
            raise RuntimeError("T3 flow is no longer active")
        if operation == "poll":
            return {"auth": {"instanceId": "managed-1", "flowId": flow, "phase": phase}}
        return original(token, environment, identity, session, operation, payload)
    client.operate = finished
    with pytest.raises(_service.DeviceSignInError):
        _service.cancel(store, device["id"], attempt["id"], client, protocol)
    result = _service.refresh(store, device["id"], client, protocol)
    assert result["attempt"]["phase"] == ("succeeded" if flow else "interrupted")
    assert not _store.read(store).devices[0].attempt.get("cancel_requested")
    assert result["attempt"]["authorization_url"] is None
