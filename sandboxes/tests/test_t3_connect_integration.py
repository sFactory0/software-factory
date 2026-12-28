"""Optional Sandboxes launch linking and lifecycle cleanup integration."""

from unittest.mock import MagicMock, patch

import pytest

from sandbox.apps import FactoryStateStore
from sandbox.core import LaunchResponse
from sandbox.t3_connect import _state
from sandbox.t3_connect._integration import auto_link_launch, cleanup_managed_sandbox

pytestmark = pytest.mark.slow_sandbox


@pytest.fixture
def signed_in_store(tmp_path):
    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    _state.modify(store, lambda state: state.model_copy(update={"account_user_id": "user-1"}))
    return store


def response():
    return LaunchResponse(sandbox_id="sb-1", app_name="test", sandbox_name="test-123",
                          t3_pair_url="https://sandbox.example/pair#token=PAIRING")


def test_auto_link_enqueues_the_owning_profile_without_rolling_back_the_launch(signed_in_store):
    launch = response()
    with patch("sandbox.t3_connect._integration.get_default_store", return_value=signed_in_store):
        result = auto_link_launch(launch, enabled=True, profile="team-a")
    assert result is launch
    assert launch.t3_connect["status"] == "linking"
    assert launch.t3_connect["profile"] == "team-a"
    assert launch.t3_pair_url.endswith("PAIRING")


def test_default_profile_auto_link_can_be_unlinked_from_the_sandbox_listing(signed_in_store):
    from sandbox.t3_connect import request_link
    with patch("sandbox.t3_connect._integration.get_default_store", return_value=signed_in_store), \
         patch("sandbox.t3_connect._integration.get_active_profile_name", return_value=None):
        launch = auto_link_launch(response(), enabled=True, profile=None)
    assert launch.t3_connect["profile"] == "default"
    assert request_link(signed_in_store, "sb-1", "default", False)["desired"] is False


def test_opt_out_never_requests_linking():
    with patch("sandbox.t3_connect._integration.get_default_store") as get_store:
        assert auto_link_launch(response(), enabled=False, profile=None).t3_connect is None
    get_store.assert_not_called()


def test_signed_out_does_not_enqueue(tmp_path):
    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    with patch("sandbox.t3_connect._integration.get_default_store", return_value=store):
        assert auto_link_launch(response(), enabled=True, profile=None).t3_connect is None
    assert not _state.read(store).links


def test_connect_enqueue_failure_still_returns_successful_connection_details():
    with patch("sandbox.t3_connect._integration.get_default_store", side_effect=RuntimeError("PRIVATE_SECRET")):
        result = auto_link_launch(response(), enabled=True, profile="team")
    assert result.sandbox_id == "sb-1"
    assert result.t3_pair_url.endswith("PAIRING")
    assert result.t3_connect["error_code"] == "enqueue_failed"
    assert "PRIVATE_SECRET" not in str(result.t3_connect)


def test_termination_cleanup_ignores_unmanaged_sandboxes_and_survives_db_outage(signed_in_store):
    with patch("sandbox.t3_connect._integration.get_default_store", return_value=signed_in_store), \
         patch("sandbox.t3_connect._integration.request_cleanup") as cleanup:
        cleanup_managed_sandbox("sb-unmanaged")
    cleanup.assert_not_called()
    with patch("sandbox.t3_connect._integration.get_default_store", side_effect=RuntimeError("offline")):
        cleanup_managed_sandbox("sb-unmanaged")


def test_status_management_is_basic_authenticated_and_does_not_return_private_credentials(signed_in_store, monkeypatch):
    from fastapi.testclient import TestClient
    from sandbox.apps import set_default_store
    from sandbox.t3_connect._models import DeviceAttempt, LinkRecord
    from sandbox.web import app

    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "password")
    _state.modify(signed_in_store, lambda state: state.model_copy(update={
        "access_token": "ACCOUNT_ACCESS_SECRET", "refresh_token": "ACCOUNT_REFRESH_SECRET",
        "attempt": DeviceAttempt(id="attempt", device_code="DEVICE_SECRET"),
        "links": [LinkRecord(sandbox_id="sb-1", proof="PROOF_SECRET")],
    }))
    set_default_store(signed_in_store)
    client = TestClient(app)
    assert client.get("/api/t3-connect").status_code == 401
    assert client.get("/api/t3-connect", headers={"Authorization": "Bearer sandbox-token"}).status_code == 401
    with patch.object(signed_in_store, "_db_put_singleton", wraps=signed_in_store._db_put_singleton) as write:
        result = client.get("/api/t3-connect", auth=("operator", "password"))
    assert result.status_code == 200
    assert "SECRET" not in result.text
    assert result.json()["links"][0]["sandbox_id"] == "sb-1"
    write.assert_not_called()
