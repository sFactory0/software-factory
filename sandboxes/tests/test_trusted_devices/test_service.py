from __future__ import annotations

import time

import pytest

from sandbox.trusted_devices import _bundle, _service, _state
from shared.image import T3_VERSION

from .conftest import FakeClient

pytestmark = pytest.mark.slow_sandbox


def _probed(store, client):
    result = _service.probe(store, "https://studio.example.com/pair#token=once", client=client)
    return result["device"]["id"]


def test_probe_creates_a_pending_device_without_exposing_secrets(store, client, factory):
    result = _service.probe(store, "https://studio.example.com/pair#token=once", client=client)
    device = result["device"]
    assert device["name"] == "studio"
    assert device["status"] == "pending"
    assert device["platform"]["server_version"] == T3_VERSION
    assert result["available"]["public_origin"] == "https://factory.example.com"
    for secret in ("identity", "session", "install_token_hash", "client_token_hash", "ssh_public_key", "install_certificate"):
        assert secret not in device
    assert "session-secret" not in str(device)


def test_probe_refuses_a_version_mismatch(store, client):
    client.probe_result["environment"]["serverVersion"] = "0.0.1"
    with pytest.raises(_service.TrustedDeviceError) as error:
        _service.probe(store, "https://studio.example.com/pair#token=once", client=client)
    assert "requires" in str(error.value)


def test_probe_refuses_missing_tools(store, client):
    client.probe_result["device"]["tools"]["curl"] = False
    with pytest.raises(_service.TrustedDeviceError) as error:
        _service.probe(store, "https://studio.example.com/pair#token=once", client=client)
    assert "curl" in str(error.value)


def test_probe_reports_openshell_readiness_from_platform_and_tools(store, client, factory):
    client.probe_result["environment"]["platform"]["arch"] = "x86_64"
    client.probe_result["device"]["tools"].update({"docker": True, "dockerRunning": True, "openshell": True, "tailscaleSsh": True})
    result = _service.probe(store, "https://studio.example.com/pair#token=once", client=client)
    readiness = result["device"]["workstation"]["openshell"]
    assert readiness == {"ready": True, "docker": True, "docker_running": True, "cli": True, "landlock": True, "tailscale_ssh": True, "reason": None}

    client.probe_result["environment"]["platform"]["arch"] = "x64"
    client.probe_result["device"].pop("arch", None)
    result = _service.probe(store, "https://studio.example.com/pair#token=once", client=client)
    assert result["device"]["workstation"]["openshell"]["ready"] is True

    client.probe_result["device"]["tools"]["dockerRunning"] = False
    result = _service.probe(store, "https://studio.example.com/pair#token=once", client=client)
    readiness = result["device"]["workstation"]["openshell"]
    assert readiness["ready"] is False
    assert "Start Docker" in readiness["reason"]


def test_install_binds_device_keys_and_records_verified_access(store, client, factory):
    device_id = _probed(store, client)
    installed = _service.install(store, device_id, client=client)
    assert installed["status"] == "ready"
    assert installed["access_state"] == "installed"
    assert installed["access"]["factory_host"] is True
    assert installed["access"]["github"] is True
    assert "installer.sh?device=" in client.commands[-1]
    assert "ghp_test_token" not in str(installed)


def test_install_refuses_without_saved_host_or_github(store, client, monkeypatch, factory):
    from sandbox.trusted_devices import _bundle

    device_id = _probed(store, client)
    monkeypatch.setattr("sandbox.github_app._runtime.connection_ready", lambda: False)
    with pytest.raises(_service.TrustedDeviceError) as error:
        _service.install(store, device_id, client=client)
    assert "GitHub" in str(error.value)


def test_install_marks_an_offline_device_and_keeps_the_record(store, client, factory):
    from sandbox.t3_device_client import RemoteError

    device_id = _probed(store, client)

    class Offline(FakeClient):
        def run(self, *args, **kwargs):
            raise RemoteError("offline", "The device is offline.")

    with pytest.raises(_service.TrustedDeviceError):
        _service.install(store, device_id, client=Offline())
    row = next(item for item in _state.read(store).devices if item.id == device_id)
    assert row.status == "offline"


def test_test_refresh_and_remove_update_the_device(store, client, factory):
    device_id = _probed(store, client)
    _service.install(store, device_id, client=client)
    checked = _service.test(store, device_id, client=client)
    assert checked["status"] == "ready"
    client.run_result = {
        "output": "__SF_DEVICE_STATUS__factory_host=ok\n__SF_DEVICE_STATUS__github=ok\n__SF_DEVICE_REFRESHED__ refreshed\n",
        "exit_code": 0,
        "session": None,
    }
    refreshed = _service.refresh(store, device_id, client=client)
    assert refreshed["last_action"]["action"] == "refresh"

    client.run_result = {"output": "__SF_DEVICE_REMOVED__removed\n", "exit_code": 0, "session": None}
    result = _service.remove(store, device_id, client=client)
    assert result["removed"] is True
    assert factory["removed"] == [device_id]
    assert all(item.id != device_id for item in _state.read(store).devices)


def test_test_refuses_an_agent_bound_to_another_factory(store, client, factory):
    device_id = _probed(store, client)
    _service.install(store, device_id, client=client)
    client.run_result = {
        "output": f"__SF_DEVICE_STATUS__device_id={'b' * 32}\n"
                  "__SF_DEVICE_STATUS__factory_host=ok\n__SF_DEVICE_STATUS__github=ok\n",
        "exit_code": 0,
        "session": None,
    }
    with pytest.raises(_service.TrustedDeviceError) as error:
        _service.test(store, device_id, client=client)
    assert "another Factory" in str(error.value)
    assert error.value.status_code == 409
    row = next(item for item in _state.read(store).devices if item.id == device_id)
    assert row.status == "mismatch"
    assert "another Factory" in row.error
    assert row.last_action["action"] == "test"
    assert row.last_action["status"] == "failed"


def test_test_accepts_the_identity_installed_for_this_device(store, client, factory):
    device_id = _probed(store, client)
    _service.install(store, device_id, client=client)
    client.run_result = {
        "output": f"__SF_DEVICE_STATUS__device_id={device_id}\n"
                  "__SF_DEVICE_STATUS__factory_host=ok\n__SF_DEVICE_STATUS__github=ok\n"
                  "__SF_DEVICE_OK__ status\n",
        "exit_code": 0,
        "session": None,
    }
    checked = _service.test(store, device_id, client=client)
    assert checked["status"] == "ready"
    assert checked["access"]["factory_host"] is True
    assert checked["access"]["github"] is True


def test_refresh_refuses_an_agent_bound_to_another_factory(store, client, factory):
    device_id = _probed(store, client)
    _service.install(store, device_id, client=client)
    client.run_result = {
        "output": f"__SF_DEVICE_STATUS__device_id={'b' * 32}\n"
                  "__SF_DEVICE_STATUS__factory_host=ok\n__SF_DEVICE_STATUS__github=ok\n"
                  "__SF_DEVICE_REFRESHED__ refreshed\n",
        "exit_code": 0,
        "session": None,
    }
    with pytest.raises(_service.TrustedDeviceError) as error:
        _service.refresh(store, device_id, client=client)
    assert "another Factory" in str(error.value)
    row = next(item for item in _state.read(store).devices if item.id == device_id)
    assert row.status == "mismatch"
    assert row.last_action["action"] == "refresh"


def test_install_refuses_an_agent_bound_to_another_factory(store, client, factory):
    device_id = _probed(store, client)
    client.run_result = {
        "output": f"__SF_DEVICE_STATUS__device_id={'b' * 32}\n"
                  "__SF_DEVICE_STATUS__factory_host=ok\n__SF_DEVICE_STATUS__github=ok\n"
                  "__SF_DEVICE_INSTALLED__ installed\n",
        "exit_code": 0,
        "session": client.probe_result["session"],
        "environment": client.probe_result["environment"],
    }
    with pytest.raises(_service.TrustedDeviceError) as error:
        _service.install(store, device_id, client=client)
    assert "another Factory" in str(error.value)
    row = next(item for item in _state.read(store).devices if item.id == device_id)
    assert row.status == "mismatch"
    assert row.access_state != "installed"


def test_canceling_a_pending_device_needs_no_terminal(store, client):
    device_id = _probed(store, client)
    result = _service.remove(store, device_id, client=client)
    assert result["removed"] is True
    assert client.commands == []
    assert not _state.read(store).devices


def test_device_install_binds_the_first_key_and_encrypts_the_bundle(store, client, factory, tmp_path):
    import base64
    import hashlib
    import subprocess

    device_id = _probed(store, client)
    token = "install-token"
    row = next(item for item in _state.read(store).devices if item.id == device_id)
    row.install_token_hash = hashlib.sha256(token.encode()).hexdigest()
    row.install_token_expires_at = time.time() + 600
    _state.modify(store, lambda state: _replace(state, row))

    def certificate(name):
        key = tmp_path / f"{name}.key"
        cert = tmp_path / f"{name}.crt"
        subprocess.run(
            ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-keyout", str(key), "-out", str(cert),
             "-days", "1", "-nodes", "-subj", f"/CN={name}"],
            check=True, capture_output=True,
        )
        return key, cert.read_text()

    def ssh_key(name):
        path = tmp_path / name
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(path)], check=True, capture_output=True)
        return path.with_suffix(".pub").read_text().strip()

    cert_key, certificate_text = certificate("device")
    public_key = ssh_key("id_ed25519")
    second_key = ssh_key("id_ed25519_second")
    _, second_certificate = certificate("other")

    with pytest.raises(_service.TrustedDeviceError) as error:
        _service.device_install(store, device_id, "wrong", certificate_text, public_key)
    assert "invalid or expired" in str(error.value)

    ciphertext = _service.device_install(store, device_id, token, certificate_text, public_key)
    encrypted = tmp_path / "bundle.pem"
    encrypted.write_text(ciphertext)
    plain = subprocess.run(
        ["openssl", "smime", "-decrypt", "-binary", "-inform", "PEM", "-in", str(encrypted), "-inkey", str(cert_key)],
        check=True, capture_output=True,
    ).stdout.decode()
    assert "format=2" in plain
    assert "github_token_b64" not in plain and "ghp_test_token" not in plain
    assert "client_token_b64=" in plain
    assert "factory_host_host=factory.example.com" in plain
    assert "backend=https://factory.example.com" in plain
    assert factory["added"][-1][0] == device_id

    with pytest.raises(_service.TrustedDeviceError) as error:
        _service.device_install(store, device_id, token, certificate_text, second_key)
    assert "bound" in str(error.value).lower()

    with pytest.raises(_service.TrustedDeviceError) as error:
        _service.device_install(store, device_id, token, second_certificate, public_key)
    assert "bound" in str(error.value).lower()

    client_token = base64.b64decode(next(
        line.split("=", 1)[1] for line in plain.splitlines() if line.startswith("client_token_b64=")
    )).decode()
    refreshed = _service.device_bundle(store, device_id, client_token)
    assert refreshed.startswith("-----BEGIN PKCS7-----") or refreshed.startswith("-----BEGIN CMS-----")
    with pytest.raises(_service.TrustedDeviceError):
        _service.device_bundle(store, device_id, "wrong-token")


def _replace(state, row):
    state.devices = [row if item.id == row.id else item for item in state.devices]
    return state


def test_device_delivery_is_not_blocked_by_an_install_action(store, client, factory, monkeypatch, tmp_path):
    import hashlib
    import threading

    device_id = _probed(store, client)
    token = "install-token"
    row = next(item for item in _state.read(store).devices if item.id == device_id)
    row.install_token_hash = hashlib.sha256(token.encode()).hexdigest()
    row.install_token_expires_at = time.time() + 600
    _state.modify(store, lambda state: _replace(state, row))

    from sandbox.trusted_devices import _bundle

    monkeypatch.setattr(_bundle, "bundle_text", lambda *args, **kwargs: "format=1\n")
    monkeypatch.setattr(_bundle, "encrypt", lambda *args, **kwargs: "-----BEGIN PKCS7-----\nx\n-----END PKCS7-----\n")
    result: list[str] = []

    action_lock = _service._lock(store, device_id)
    action_lock.acquire()
    try:
        thread = threading.Thread(
            target=lambda: result.append(
                _service.device_install(
                    store, device_id, token,
                    "-----BEGIN CERTIFICATE-----\ncert\n-----END CERTIFICATE-----",
                    _public_key(tmp_path),
                )
            )
        )
        thread.start()
        thread.join(5)
        assert not thread.is_alive(), "delivery waited for the install action lock"
        assert result and result[0].startswith("-----BEGIN PKCS7-----")
    finally:
        action_lock.release()


def _public_key(tmp_path):
    import subprocess

    path = tmp_path / "id_ed25519"
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(path)], check=True, capture_output=True)
    return path.with_suffix(".pub").read_text().strip()


def test_install_keeps_installed_access_visible_when_a_check_fails(store, client, factory):
    device_id = _probed(store, client)
    client.run_result = {
        "output": "__SF_DEVICE_STATUS__factory_host=ok\n__SF_DEVICE_STATUS__github=failed\n"
                  "__SF_DEVICE_INSTALLED__ installed\n",
        "exit_code": 0,
        "session": client.probe_result["session"],
        "environment": client.probe_result["environment"],
    }
    installed = _service.install(store, device_id, client=client)
    assert installed["access_state"] == "installed"
    assert installed["status"] == "error"
    assert installed["access"]["factory_host"] is True
    assert installed["access"]["github"] is False
    assert installed["error"]
    assert installed["last_action"]["status"] == "partial"


def test_removal_revokes_the_host_key_before_an_offline_device_cleanup(store, client, factory):
    from sandbox.t3_device_client import RemoteError

    device_id = _probed(store, client)
    _service.install(store, device_id, client=client)

    class Offline(FakeClient):
        def run(self, *args, **kwargs):
            raise RemoteError("offline", "The device is offline.")

    with pytest.raises(_service.TrustedDeviceError) as error:
        _service.remove(store, device_id, client=Offline())
    assert "revoked" in str(error.value)
    row = next(item for item in _state.read(store).devices if item.id == device_id)
    assert row.access_state == "removing"
    assert row.host_key_removed is True
    assert row.device_cleaned is False
    assert row.status == "offline"
    assert factory["removed"] == [device_id]
    with pytest.raises(_service.TrustedDeviceError):
        _service.refresh(store, device_id, client=Offline())
    with pytest.raises(_service.TrustedDeviceError) as guarded:
        _service.device_bundle(store, device_id, "some-token")
    assert "being removed" in str(guarded.value)
    with pytest.raises(_service.TrustedDeviceError) as guarded:
        _service.install(store, device_id, client=Offline())
    assert "being removed" in str(guarded.value)


def test_device_token_fetches_short_lived_token_through_bound_client_credential(store, client, factory, monkeypatch):
    import base64

    from sandbox.github_app._client import InstallationToken
    from sandbox.trusted_devices import _token

    device_id = _probed(store, client)
    row = next(item for item in _state.read(store).devices if item.id == device_id)
    row.client_token_hash = _bundle.token_hash("device-client-token")
    row.install_certificate = "-----BEGIN CERTIFICATE-----\ncert\n-----END CERTIFICATE-----"
    row.ssh_public_key = "ssh-ed25519 AAAA"
    row.access_state = "installed"
    _state.modify(store, lambda state: _replace(state, row))
    monkeypatch.setattr(
        "sandbox.github_app._runtime.runtime_installation_token",
        lambda: InstallationToken("ghs_device_runtime", "2099-01-01T00:00:00Z"),
    )
    assert _token.device_token(store, device_id, "device-client-token") == {
        "token": "ghs_device_runtime", "expires_at": "2099-01-01T00:00:00Z",
    }
    with pytest.raises(_service.TrustedDeviceError) as error:
        _token.device_token(store, device_id, "wrong-token")
    assert error.value.status_code == 401
    row.access_state = "removing"
    _state.modify(store, lambda state: _replace(state, row))
    with pytest.raises(_service.TrustedDeviceError) as error:
        _token.device_token(store, device_id, "device-client-token")
    assert error.value.status_code == 409
