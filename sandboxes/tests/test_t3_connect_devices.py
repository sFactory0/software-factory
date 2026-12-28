"""Account inventory and explicit host removal contracts."""
import pytest

from sandbox.apps._store import FactoryStateStore
from sandbox.t3_connect import _state, request_link
from sandbox.t3_connect._devices import DeviceAccessError, list_devices, remove_device
from sandbox.t3_connect._models import ConnectState, LinkRecord
from sandbox.t3_connect._protocol import ErrorCategory, ProtocolError

pytestmark = pytest.mark.slow_sandbox


class Protocol:
    def __init__(self, rows=None, capacity=None):
        self.rows = rows or []
        self.capacity = capacity or {"available": False, "link": None}
        self.deleted = []
        self.fail_delete = None
        self.fail_list = None
        self.fail_capacity = None
        self.during_delete = None

    def refresh_token(self, _refresh):
        raise ProtocolError(ErrorCategory.AUTH, "refresh")

    def list_links(self, _token):
        if self.fail_list: raise self.fail_list
        return self.rows

    def get_t3chat_link(self, _token):
        if self.fail_capacity: raise self.fail_capacity
        return self.capacity

    def delete_link(self, _token, environment_id):
        self.deleted.append(environment_id)
        if self.during_delete: self.during_delete()
        if self.fail_delete: raise self.fail_delete


class Adapter:
    def __init__(self, running=True, fail=False):
        self.running, self.fail, self.cleared = running, fail, []
    def clear_config(self, sid, profile):
        self.cleared.append((sid, profile))
        if self.fail: raise RuntimeError("secret")
    def is_running(self, _sid, _profile): return self.running


def setup(tmp_path, links=()):
    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    _state.modify(store, lambda _: ConnectState(account_user_id="user", access_token="access-secret",
        refresh_token="refresh-secret", token_expires_at=4_000_000_000, links=list(links)))
    return store


@pytest.mark.parametrize("body,limit,plan", [
    ({"available": False}, 3, "free"),
    ({"available": True, "link": {"plan": "pro"}}, 10, "pro"),
    ({"available": True, "link": {"plan": "premier"}}, 100, "premier"),
    ({"available": True, "maxTunnelsOverride": 7}, 7, "override"),
])
def test_inventory_capacity_and_host_classification(tmp_path, body, limit, plan):
    links = [LinkRecord(sandbox_id="one", profile="test", status="linked", environment_id="factory-1"),
             LinkRecord(sandbox_id="two", profile="prod", status="linked", remote_id="factory-2")]
    store = setup(tmp_path, links)
    protocol = Protocol([
        {"environmentId": "factory-1", "label": "Test"},
        {"environmentId": "factory-2", "label": "Prod"},
        {"environmentId": "external", "label": "Phone"},
    ], body)
    result = list_devices(store, protocol=protocol)
    assert {d["source"] for d in result["devices"]} == {"factory_sandbox", "external_host"}
    assert {d["profile"] for d in result["devices"] if d["source"] == "factory_sandbox"} == {"test", "prod"}
    assert result["capacity"]["registered_count"] == 3
    assert result["capacity"]["occupied_slots"] is None
    assert result["capacity"]["usage_known"] is False
    assert result["capacity"]["max_slots"] == limit
    assert result["capacity"]["plan"] == plan


def test_capacity_failure_degrades_but_auth_fences(tmp_path):
    store = setup(tmp_path)
    protocol = Protocol([{"environmentId": "x"}])
    protocol.fail_capacity = ProtocolError(ErrorCategory.TRANSIENT, "get t3chat link")
    assert list_devices(store, protocol=protocol)["capacity"]["limit_known"] is False
    protocol.fail_capacity = ProtocolError(ErrorCategory.AUTH, "get t3chat link")
    with pytest.raises(DeviceAccessError) as error: list_devices(store, protocol=protocol)
    assert error.value.status == 409 and "access-secret" not in str(error.value)
    assert _state.read(store).reauth_required


def test_list_auth_and_external_removal_do_not_create_managed_link(tmp_path):
    store = setup(tmp_path)
    protocol = Protocol([{"environmentId": "outside"}])
    protocol.fail_list = ProtocolError(ErrorCategory.AUTH, "list links")
    with pytest.raises(DeviceAccessError): list_devices(store, protocol=protocol)
    assert _state.read(store).reauth_required
    store = setup(tmp_path)
    protocol = Protocol([{"environmentId": "other"}])
    result = remove_device(store, "outside", protocol=protocol)
    assert protocol.deleted == ["outside"]
    assert result["source"] == "external_host" and result["inventory"]
    assert _state.read(store).links == []


def test_factory_removal_cleans_or_retains_background_intent(tmp_path):
    row = LinkRecord(sandbox_id="sb", profile="p", status="linked", desired=True,
                     environment_id="env", remote_id="env")
    store = setup(tmp_path, [row])
    adapter = Adapter()
    result = remove_device(store, "env", protocol=Protocol(), adapter=adapter)
    saved = _state.read(store).links[0]
    assert result["source"] == "factory_sandbox" and saved.status == "unlinked"
    assert saved.desired is False and adapter.cleared == [("sb", "p")]
    row = LinkRecord(sandbox_id="sb", profile="p", status="linked", desired=True, environment_id="env", remote_id="env")
    store = setup(tmp_path, [row])
    result = remove_device(store, "env", protocol=Protocol(), adapter=Adapter(fail=True))
    saved = _state.read(store).links[0]
    assert result["inventory_error"] is None and saved.status == "unlinking" and saved.remote_revoked


def test_failed_delete_and_generation_fence(tmp_path):
    store = setup(tmp_path, [LinkRecord(sandbox_id="sb", profile="p", status="linked", desired=True, environment_id="env", remote_id="env")])
    protocol = Protocol(); protocol.fail_delete = ProtocolError(ErrorCategory.TRANSIENT, "delete", 503)
    with pytest.raises(DeviceAccessError) as error: remove_device(store, "env", protocol=protocol)
    assert error.value.status == 502 and "refresh-secret" not in str(error.value)
    failed = _state.read(store).links[0]
    assert failed.desired is False and failed.status == "unlinking" and failed.error_code == "transient"
    store = setup(tmp_path, [LinkRecord(sandbox_id="sb", profile="p", status="linked", desired=False, environment_id="env", remote_id="env")])
    protocol = Protocol()
    protocol.during_delete = lambda: request_link(store, "sb", "p", True)
    adapter = Adapter()
    remove_device(store, "env", protocol=protocol, adapter=adapter)
    latest = _state.read(store).links[0]
    assert latest.desired is True and latest.status == "linking" and adapter.cleared == []


def test_followup_inventory_failures_keep_removal_success(tmp_path):
    for category, expected in [(ErrorCategory.TRANSIENT, "could not be loaded"), (ErrorCategory.AUTH, "Re-login")]:
        store = setup(tmp_path)
        protocol = Protocol()
        protocol.fail_list = ProtocolError(category, "list links", 503)
        result = remove_device(store, "external", protocol=protocol)
        assert result["inventory"] is None and expected in result["inventory_error"]


def test_expired_token_refreshes_and_stopped_sandbox_finishes_cleanup(tmp_path):
    from types import SimpleNamespace

    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    row = LinkRecord(sandbox_id="sb", profile="p", status="linked", desired=True, environment_id="env", remote_id="env")
    _state.modify(store, lambda _: ConnectState(
        account_user_id="user", access_token="old-access", refresh_token="old-refresh",
        token_expires_at=0, disconnect_pending=True, links=[row],
    ))

    class RefreshingProtocol(Protocol):
        def refresh_token(self, refresh):
            assert refresh == "old-refresh"
            return SimpleNamespace(access_token="fresh-access", refresh_token="fresh-refresh", expires_in=3600)

    result = remove_device(store, "env", protocol=RefreshingProtocol(), adapter=Adapter(running=False, fail=True), clock=lambda: 100.0)
    assert result["account"]["status"] == "signed_out"
    saved = _state.read(store)
    assert saved.access_token is None and saved.links[0].status == "unlinked"

    _state.modify(store, lambda _: ConnectState(account_user_id="user", access_token="old", refresh_token="bad", token_expires_at=0))
    with pytest.raises(DeviceAccessError) as err:
        list_devices(store, protocol=Protocol(), clock=lambda: 100.0)
    assert err.value.status == 409 and _state.read(store).reauth_required
