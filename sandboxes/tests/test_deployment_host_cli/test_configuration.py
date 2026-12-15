"""Explicit configuration refresh preserves structured credentials and literal strings."""

import base64
import json

import pytest

from sandbox import host_ssh
from sandbox.app_deploy._config import serialize_dotenv
from sandbox.deployment_cli._operator import main
from sandbox.deployment_host import DeploymentStore, SnapshotStore


@pytest.mark.parametrize("b64_name", [host_ssh.PRIVATE_KEY_B64, "RESOURCE_PLANE_SSH_PRIVATE_KEY_B64"])
def test_refresh_round_trips_json_quotes_backslashes_and_private_key(monkeypatch, tmp_path, b64_name):
    monkeypatch.setenv("FACTORY_DEPLOYMENT_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("FACTORY_DEPLOYMENT_SNAPSHOT_DIR", str(tmp_path / "snapshots"))
    private = "-----BEGIN TEST PRIVATE KEY-----\nnot-a-real-key\n-----END TEST PRIVATE KEY-----\n"
    profiles = json.dumps([{"name": "test", "token_id": "fake-id", "token_secret": "fake-secret"}])
    values = {"MODAL_TOKENS": profiles, "CUSTOM_KEY": 'literal "quotes" \\path ${UNCHANGED}',
              b64_name: base64.b64encode(private.encode()).decode()}
    source = tmp_path / "refresh.env"
    source.write_text(serialize_dotenv(values))
    assert main(["refresh-config", str(source)]) == 0
    config_id = DeploymentStore().control_status()["active_config"]
    restored = SnapshotStore().get(config_id)
    assert "MODAL_TOKENS" not in restored
    assert "CUSTOM_KEY" not in restored
    assert restored[host_ssh.PRIVATE_KEY] == private
    assert "RESOURCE_PLANE_SSH_PRIVATE_KEY" not in restored
    assert "RESOURCE_PLANE_SSH_PRIVATE_KEY_B64" not in restored and host_ssh.PRIVATE_KEY_B64 not in restored
