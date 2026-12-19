import json
import os
import re
import shutil
import socket
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace
from urllib.request import urlopen

import pytest
from sandbox.t3_device_client import DeviceClient, RemoteError
from scripts.process_tree import stop_process_tree


@pytest.mark.native_t3
@pytest.mark.skipif(not shutil.which("node"), reason="Node.js is required")
def test_node_transport_unit_and_native_protocol_suite():
    test_file = Path(__file__).parent / "test_t3_device_transport.mjs"
    env = {
        key: value
        for key, value in os.environ.items()
        if not re.search(r"TOKEN|SECRET|PASSWORD|CREDENTIAL|API_KEY|PRIVATE_KEY", key, re.IGNORECASE)
        and key not in {"T3CODE_HOME", "T3_HOME", "NODE_OPTIONS"}
    }
    node = subprocess.Popen(
        ["node", "--test", str(test_file)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
    )
    try:
        stdout, stderr = node.communicate(timeout=60)
    except subprocess.TimeoutExpired as error:
        stop_process_tree(node, grace=5)
        try:
            remaining_out, remaining_err = node.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            remaining_out, remaining_err = "", ""
        as_text = lambda value: value.decode("utf-8", errors="replace") if isinstance(value, bytes) else (value or "")
        stdout = as_text(error.stdout) + as_text(remaining_out)
        stderr = as_text(error.stderr) + as_text(remaining_err)
        raise AssertionError(
            f"native T3 protocol suite timed out\n{stdout[-4000:]}{stderr[-2000:]}"
        ) from None
    assert node.returncode == 0, stdout[-4000:] + stderr[-2000:]


def test_node_identity_contains_private_jwk_and_thumbprintable_public_key():
    identity = DeviceClient().new_identity()

    assert identity["privateJwk"]["kty"] == "EC"
    assert identity["privateJwk"]["crv"] == "P-256"
    assert set(identity["privateJwk"]) == {"kty", "crv", "x", "y", "d"}


def test_transport_uses_stdin_and_keeps_secrets_out_of_argv(monkeypatch):
    seen = {}

    def run(args, **kwargs):
        seen.update(args=args, **kwargs)
        return SimpleNamespace(
            returncode=0, stdout='{"result":{"hosts":[]}}', stderr=""
        )

    monkeypatch.setattr("sandbox.t3_device_client.subprocess.run", run)
    assert DeviceClient().discover("connect-secret") == []
    assert "connect-secret" not in seen["args"]
    assert json.loads(seen["input"])["accessToken"] == "connect-secret"


def test_remote_error_only_exposes_allowlisted_fields_and_approval_code(monkeypatch):
    monkeypatch.setattr(
        "sandbox.t3_device_client.subprocess.run",
        lambda *_args, **_kwargs: SimpleNamespace(
            returncode=0,
            stdout=json.dumps(
                {
                    "error": {
                        "code": "approval_required",
                        "message": "https://host.invalid/?token=secret raw-frame",
                        "approval_code": "ABCD-EFGH",
                        "frame": "secret",
                    }
                }
            ),
            stderr="also secret",
        ),
    )

    with pytest.raises(RemoteError) as caught:
        DeviceClient().discover("token")
    assert caught.value.code == "approval_required"
    assert caught.value.approval_code == "ABCD-EFGH"
    assert (
        str(caught.value)
        == "Approve this device in the T3 host's Sharing & access settings."
    )
    assert "secret" not in str(caught.value)
    assert not hasattr(caught.value, "frame")


def test_malformed_node_output_is_safe_protocol_error(monkeypatch):
    monkeypatch.setattr(
        "sandbox.t3_device_client.subprocess.run",
        lambda *_args, **_kwargs: SimpleNamespace(
            returncode=0, stdout="secret malformed", stderr="secret"
        ),
    )

    with pytest.raises(RemoteError) as caught:
        DeviceClient().discover("token")
    assert caught.value.code == "protocol"
    assert "secret" not in str(caught.value)


def test_only_native_operations_are_forwarded(monkeypatch):
    seen = {}

    def run(_args, **kwargs):
        seen.update(json.loads(kwargs["input"]))
        return SimpleNamespace(
            returncode=0,
            stdout='{"result":{"auth":{"phase":"waiting"},"session":{}}}',
            stderr="",
        )

    monkeypatch.setattr("sandbox.t3_device_client.subprocess.run", run)
    result = DeviceClient().operate(
        "token",
        "env-1",
        {"privateJwk": {}},
        None,
        "complete",
        {
            "instanceId": "codex",
            "flowId": "flow-1",
            "callbackUrl": "http://localhost:1455/callback?code=x",
        },
    )
    assert result["auth"]["phase"] == "waiting"
    assert seen["action"] == "complete"
    assert seen["payload"]["callbackUrl"].startswith("http://localhost")

    with pytest.raises(ValueError):
        DeviceClient().operate("token", "env-1", {}, None, "managed_handoff")


@pytest.mark.native_t3
@pytest.mark.skipif(
    not (Path("/opt/t3/t3").is_file() or shutil.which("t3")),
    reason="pinned T3 binary is not installed",
)
def test_pinned_local_t3_server_publishes_environment_descriptor(tmp_path):
    binary = "/opt/t3/t3" if Path("/opt/t3/t3").is_file() else shutil.which("t3")
    base = tmp_path / "t3"
    (base / "userdata").mkdir(parents=True)
    (base / "userdata/settings.json").write_text(
        json.dumps(
            {
                "providerInstances": {"codex": {"driver": "codex", "enabled": False}},
                "enableProviderUpdateChecks": False,
            }
        )
    )
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    process = subprocess.Popen(
        [
            binary,
            "serve",
            "--base-dir",
            str(base),
            "--port",
            str(port),
            "--host",
            "127.0.0.1",
        ],
        cwd=tmp_path,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + 20
        while not (base / "userdata/server-runtime.json").exists():
            assert process.poll() is None, (
                "Pinned local T3 server exited during startup"
            )
            assert time.monotonic() < deadline, (
                "Pinned local T3 server startup timed out"
            )
            time.sleep(0.1)
        with urlopen(
            f"http://127.0.0.1:{port}/.well-known/t3/environment", timeout=5
        ) as response:
            descriptor = json.loads(response.read())
        assert descriptor["environmentId"]
        assert descriptor["label"]
        assert descriptor["serverVersion"]
        assert isinstance(descriptor["capabilities"], dict)
    finally:
        stop_process_tree(process, grace=10)
