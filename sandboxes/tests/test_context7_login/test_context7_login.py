"""The Context7 device flow: registration, pending reuse, approval, refusal, expiry, and key confidentiality."""

import json

import pytest

from sandbox.context7_login import _client
from sandbox.host_config import HostConfig

pytestmark = pytest.mark.slow_sandbox


def test_start_registers_once_and_returns_only_the_public_code(service, fake):
    view = service.start()

    assert view["pending"]["user_code"] == "ABCD-EFGH"
    assert view["pending"]["verification_uri"].startswith("https://context7.com/oauth/device")
    assert "device_code" not in json.dumps(view) and "device-secret" not in json.dumps(view)
    assert fake.registrations == 1
    assert service.start() == view
    assert fake.registrations == 1


def test_a_pending_flow_returns_the_same_view(service, fake):
    started = service.start()
    assert service.poll() == started


def test_an_approved_flow_stores_the_api_key_and_clears_the_pending_flow(service, fake):
    service.start()
    fake.token = "approved"

    result = service.poll()

    assert result["connected"] is True and result["pending"] is None
    assert result["item"]["key"] == "context7_api_key" and result["item"]["configured"] is True
    assert HostConfig(store=service.store).resolve("context7_api_key") == "ctx7sk-test"
    assert "ctx7sk-test" not in json.dumps(result) and "access-secret" not in json.dumps(result)
    assert service.view() == {"pending": None}


@pytest.mark.parametrize("token, error", [("denied", _client.Denied), ("expired", _client.Expired)])
def test_a_refused_or_expired_flow_clears_the_pending_flow(service, fake, token, error):
    service.start()
    fake.token = token

    with pytest.raises(error):
        service.poll()

    assert service.view() == {"pending": None}


def test_an_expired_pending_flow_is_cleared_before_polling(service, fake, monkeypatch):
    service.start()
    monkeypatch.setattr("sandbox.context7_login._service.is_expired", lambda _: True)

    with pytest.raises(_client.Expired):
        service.poll()

    assert service.view() == {"pending": None}


def test_a_refused_api_key_clears_the_pending_flow_and_keeps_no_key(service, fake):
    service.start()
    fake.token = "approved"
    fake.key_status = 403

    with pytest.raises(_client.Denied):
        service.poll()

    assert service.view() == {"pending": None}
    assert HostConfig(store=service.store).resolve("context7_api_key") is None


def test_cancel_clears_only_the_pending_flow_and_keeps_the_registered_client(service, fake):
    service.start()
    assert service.cancel() == {"pending": None}
    assert service.start()["pending"]["user_code"] == "ABCD-EFGH"
    assert fake.registrations == 1


def test_poll_without_a_flow_is_not_found(service):
    with pytest.raises(KeyError):
        service.poll()
