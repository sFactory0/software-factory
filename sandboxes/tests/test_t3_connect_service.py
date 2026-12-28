"""Durable intent and redaction tests for T3 Connect."""

from sandbox.apps._store import FactoryStateStore
from sandbox.t3_connect import begin_login, cancel_login, disconnect, request_cleanup, request_link, status
from sandbox.t3_connect._worker import ConnectWorker
import pytest

pytestmark = pytest.mark.slow_sandbox


def store(tmp_path):
    return FactoryStateStore(db_path=tmp_path / "factory.db")


def signed_in(db):
    from sandbox.t3_connect import _state
    from sandbox.t3_connect._models import ConnectState
    _state.modify(db, lambda _: ConnectState(
        account_user_id="user-1", account_email="a@example.test",
        access_token="secret-access", refresh_token="secret-refresh", token_expires_at=4_000_000_000,
    ))


def test_account_and_attempt_views_never_expose_credentials(tmp_path):
    db = store(tmp_path)
    signed_in(db)
    view = begin_login(db)
    assert view["status"] == "signed_in"
    assert view["attempt"]["status"] == "pending"
    assert "secret-access" not in str(view)
    assert "secret-refresh" not in str(view)
    attempt = view["attempt"]["id"]
    cancelled = cancel_login(db)
    assert cancelled["attempt"]["id"] == attempt
    assert cancelled["attempt"]["status"] == "cancelled"


def test_link_intent_is_durable_and_cleanup_only_affects_managed_links(tmp_path):
    db = store(tmp_path)
    signed_in(db)
    link = request_link(db, "sb-1", "profile-a", True, "demo")
    assert link["status"] == "linking" and link["desired"] is True
    reopened = store(tmp_path)
    assert status(reopened)["links"][0]["sandbox_id"] == "sb-1"
    request_cleanup(reopened, "unmanaged")
    assert status(reopened)["links"][0]["desired"] is True
    request_cleanup(reopened, "sb-1")
    assert status(reopened)["links"][0]["desired"] is False


def test_disconnect_retains_account_while_remote_cleanup_is_pending(tmp_path):
    db = store(tmp_path)
    signed_in(db)
    request_link(db, "sb-1", "p", True)
    from sandbox.t3_connect import _state
    from sandbox.t3_connect._models import LinkRecord
    _state.modify(db, lambda state: state.model_copy(update={
        "links": [LinkRecord(sandbox_id="sb-1", profile="p", desired=True, status="linked", remote_id="owned")]
    }))
    view = disconnect(db)
    assert view["status"] == "disconnect_pending"
    assert view["account"]["user_id"] == "user-1"
    assert view["links"][0]["desired"] is False


def test_login_switch_and_profile_all_are_rejected(tmp_path):
    db = store(tmp_path)
    assert status(db)["status"] == "signed_out"
    try:
        request_link(db, "sb", "all", True)
    except ValueError as exc:
        assert "specific" in str(exc)
    else:
        raise AssertionError("profile=all must be rejected")


class FakeProtocol:
    relay_url = "https://relay.example.test"

    def __init__(self):
        self.remote = []
        self.deleted = []
        self.delete_fails = False

    def create_challenge(self, _token, **_flags):
        return {"challenge": "challenge"}

    def create_link(self, _token, proof, **_flags):
        assert proof == "proof"
        entry = {
            "environmentId": "environment-1", "relayIssuer": self.relay_url,
            "cloudUserId": "user-1", "environmentCredential": "remote-secret",
            "cloudMintPublicKey": "public-key", "endpointRuntime": {"url": "https://tunnel.test"},
        }
        self.remote.append(entry)
        return entry

    def list_links(self, _token):
        return list(self.remote)

    def delete_link(self, _token, environment_id):
        if self.delete_fails:
            raise RuntimeError("provider secret must not escape")
        self.deleted.append(environment_id)
        self.remote = [item for item in self.remote if item["environmentId"] != environment_id]


class FakeAdapter:
    def __init__(self):
        self.config = None
        self.clears = 0

    def is_running(self, _sandbox, _profile):
        return True

    def describe(self, _sandbox, profile):
        return {"environment_id": "environment-1", "port": 4180, "name": "demo", "profile": profile}

    def link_proof(self, _sandbox, _profile, payload):
        assert payload["challenge"] == "challenge"
        assert payload["endpoint"]["providerKind"] == "cloudflare_tunnel"
        return "proof"

    def apply_config(self, _sandbox, _profile, config):
        self.config = config

    def clear_config(self, _sandbox, _profile):
        self.clears += 1
        self.config = None


def test_worker_links_persists_and_does_not_revoke_healthy_link(tmp_path):
    db = store(tmp_path)
    signed_in(db)
    request_link(db, "sb-1", "profile-a", True)
    protocol, adapter = FakeProtocol(), FakeAdapter()
    worker = ConnectWorker(db, protocol, adapter)

    worker.step()
    assert status(db)["links"][0]["status"] == "linked"
    assert adapter.config["environmentCredential"] == "remote-secret"
    assert "remote-secret" not in str(status(db))
    worker.step()
    assert status(db)["links"][0]["status"] == "linked"
    assert protocol.deleted == []

    request_link(db, "sb-1", "profile-a", False)
    worker.step()
    assert status(db)["links"][0]["status"] == "unlinked"
    assert protocol.deleted == ["environment-1"]
    assert adapter.config is None


def test_disconnect_reauth_precedes_pending_and_allows_cleanup_login(tmp_path):
    db = store(tmp_path)
    signed_in(db)
    from sandbox.t3_connect import _state
    from sandbox.t3_connect._models import LinkRecord
    _state.modify(db, lambda state: state.model_copy(update={
        "disconnect_pending": True, "reauth_required": True,
        "links": [LinkRecord(sandbox_id="sb", status="unlinking", remote_id="owned")],
    }))
    assert status(db)["status"] == "reauth_required"
    assert begin_login(db)["attempt"]["status"] == "pending"


def test_refresh_rotation_is_saved_atomically(tmp_path):
    db = store(tmp_path)
    signed_in(db)
    from sandbox.t3_connect import _state
    _state.modify(db, lambda state: state.model_copy(update={"token_expires_at": 0}))

    class Refreshing(FakeProtocol):
        def refresh_token(self, old):
            assert old == "secret-refresh"
            return type("Token", (), {"access_token": "rotated-access", "refresh_token": "rotated-refresh", "expires_in": 3600})()

    worker = ConnectWorker(db, Refreshing(), FakeAdapter())
    assert worker._access_token() == "rotated-access"
    saved = _state.read(db)
    assert saved.access_token == "rotated-access"
    assert saved.refresh_token == "rotated-refresh"


def test_capacity_waits_for_explicit_retry(tmp_path):
    from sandbox.t3_connect._protocol import ErrorCategory, ProtocolError
    db = store(tmp_path)
    signed_in(db)
    request_link(db, "sb-1", "p", True)

    class Capacity(FakeProtocol):
        attempts = 0

        def create_link(self, *args, **kwargs):
            self.attempts += 1
            if self.attempts == 1:
                raise ProtocolError(ErrorCategory.CAPACITY, "create link")
            return super().create_link(*args, **kwargs)

    protocol, adapter = Capacity(), FakeAdapter()
    worker = ConnectWorker(db, protocol, adapter)
    worker.step()
    assert status(db)["links"][0]["status"] == "capacity"
    worker.step()
    assert protocol.attempts == 1
    request_link(db, "sb-1", "p", True)
    worker.step()
    assert protocol.attempts == 2
    assert status(db)["links"][0]["status"] == "linked"


def test_disconnect_recovers_remote_created_before_lost_response(tmp_path):
    db = store(tmp_path)
    signed_in(db)
    request_link(db, "sb-1", "p", True)

    class LostResponse(FakeProtocol):
        def create_link(self, *args, **kwargs):
            super().create_link(*args, **kwargs)
            raise RuntimeError("timeout after server accepted create")

    protocol, adapter = LostResponse(), FakeAdapter()
    ConnectWorker(db, protocol, adapter).step()
    assert status(db)["links"][0]["status"] == "linking"
    assert status(db)["links"][0]["desired"] is True
    assert disconnect(db)["status"] == "disconnect_pending"

    ConnectWorker(db, protocol, adapter).step()
    assert protocol.deleted == ["environment-1"]
    assert status(db)["status"] == "signed_out"


def test_cleanup_failure_survives_store_reopen_and_retries(tmp_path):
    import time
    clock = [time.time()]
    db = store(tmp_path)
    signed_in(db)
    request_link(db, "sb-1", "p", True)
    protocol, adapter = FakeProtocol(), FakeAdapter()
    worker = ConnectWorker(db, protocol, adapter, clock=lambda: clock[0])
    worker.step()
    protocol.delete_fails = True
    request_link(db, "sb-1", "p", False)
    worker.step()
    assert status(db)["links"][0]["status"] == "unlinking"

    protocol.delete_fails = False
    reopened = store(tmp_path)
    retried = ConnectWorker(reopened, protocol, adapter, clock=lambda: clock[0])
    retried.step()
    assert status(reopened)["links"][0]["status"] == "unlinking"
    clock[0] += 3
    retried.step()
    assert status(reopened)["links"][0]["status"] == "unlinked"
    assert protocol.deleted == ["environment-1"]


def test_stale_link_operation_is_fenced_by_new_user_intent(tmp_path):
    db = store(tmp_path)
    signed_in(db)
    request_link(db, "sb-1", "p", True)

    class RacingAdapter(FakeAdapter):
        changed = False

        def link_proof(self, sandbox_id, profile, payload):
            if not self.changed:
                self.changed = True
                request_link(db, sandbox_id, profile, False)
            return super().link_proof(sandbox_id, profile, payload)

    protocol, adapter = FakeProtocol(), RacingAdapter()
    ConnectWorker(db, protocol, adapter).step()
    assert protocol.deleted == ["environment-1"]
    assert status(db)["links"][0]["desired"] is False
    ConnectWorker(db, protocol, adapter).step()
    assert status(db)["links"][0]["status"] == "unlinked"


def test_multiple_links_and_cleanup_are_not_starved_by_an_idle_record(tmp_path):
    db = store(tmp_path)
    signed_in(db)

    class Protocol(FakeProtocol):
        def create_link(self, token, proof, **flags):
            result = super().create_link(token, "proof", **flags)
            result["environmentId"] = proof
            return result

    class Adapter(FakeAdapter):
        def describe(self, sandbox, profile):
            return {**super().describe(sandbox, profile), "environment_id": sandbox}

        def link_proof(self, sandbox, profile, payload):
            return sandbox

    protocol, adapter = Protocol(), Adapter()
    request_link(db, "sb-1", "p", True)
    request_link(db, "sb-2", "p", True)
    worker = ConnectWorker(db, protocol, adapter)
    worker.step()
    assert [row["status"] for row in status(db)["links"]] == ["linked", "linked"]
    request_link(db, "sb-1", "p", False)
    worker.step()
    assert [row["status"] for row in status(db)["links"]] == ["unlinked", "linked"]
    assert protocol.deleted == ["sb-1"]


def test_repeated_enabled_request_preserves_a_healthy_registration(tmp_path):
    db = store(tmp_path)
    signed_in(db)
    request_link(db, "sb-1", "p", True)
    protocol, adapter = FakeProtocol(), FakeAdapter()
    worker = ConnectWorker(db, protocol, adapter)
    worker.step()
    assert request_link(db, "sb-1", "p", True)["status"] == "linked"
    worker.step()
    assert len(protocol.remote) == 1 and not protocol.deleted


def test_upstream_access_is_revoked_even_when_local_sandbox_is_unreachable(tmp_path):
    from sandbox.t3_connect import _state
    db = store(tmp_path)
    signed_in(db)
    request_link(db, "sb-1", "p", True)
    protocol, adapter = FakeProtocol(), FakeAdapter()
    worker = ConnectWorker(db, protocol, adapter)
    worker.step()
    disconnect(db)
    adapter.clear_config = lambda *args: (_ for _ in ()).throw(RuntimeError("outage"))
    adapter.is_running = lambda *args: (_ for _ in ()).throw(RuntimeError("unknown"))
    worker.step()
    assert protocol.deleted == ["environment-1"]
    assert _state.read(db).links[0].remote_revoked is True
    assert status(db)["status"] == "disconnect_pending"


def test_failed_configuration_cleans_its_registration_before_retry_and_stops(tmp_path):
    import time
    db = store(tmp_path)
    signed_in(db)
    request_link(db, "sb-1", "p", True)
    protocol, adapter = FakeProtocol(), FakeAdapter()
    adapter.apply_config = lambda *args: (_ for _ in ()).throw(RuntimeError("config unavailable"))
    clock = [time.time()]
    worker = ConnectWorker(db, protocol, adapter, clock=lambda: clock[0])
    for _ in range(8):
        worker.step()
        clock[0] += 60
    assert status(db)["links"][0]["status"] == "error"
    assert not protocol.remote
    assert len(protocol.deleted) == 3

