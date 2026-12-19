from __future__ import annotations

import base64
import json
import os
import shutil
import stat
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs

import pytest

from sandbox.trusted_devices._bundle import installer_script

pytestmark = pytest.mark.slow_sandbox


INSTALLER = Path(__file__).parents[2] / "sandbox" / "trusted_devices" / "installer.sh"


def _write_exec(path: Path, text: str) -> None:
    path.write_text(text)
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


def _fake_tools(home: Path, real_curl: str, bin_dir: Path) -> None:
    bin_dir.mkdir()
    _write_exec(bin_dir / "curl", f"""#!/bin/sh
case "$*" in
  *api.github.com*) exit 0 ;;
esac
exec '{real_curl}' "$@"
""")
    _write_exec(bin_dir / "ssh", "#!/bin/sh\nexit 0\n")


def test_status_reports_missing_install(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    result = subprocess.run(
        ["sh", str(INSTALLER), "status"],
        env={**os.environ, "HOME": str(home), "XDG_CONFIG_HOME": str(home / ".config")},
        capture_output=True, text=True, timeout=30,
    )
    assert "installed=no" in result.stdout
    assert "__SF_DEVICE_ERROR__" in result.stdout
    assert result.returncode == 1


def test_install_status_fetch_token_and_remove_round_trip(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    bin_dir = tmp_path / "bin"
    _fake_tools(home, shutil.which("curl") or "/usr/bin/curl", bin_dir)
    device_id = "a" * 32
    client_token = "client-token-value"
    known_hosts = "factory.example.com ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAITest\n"
    bundle_lines = "\n".join([
        "format=2",
        f"device_id={device_id}",
        f"backend={{backend}}",
        f"client_token_b64={base64.b64encode(client_token.encode()).decode()}",
        "factory_host_host=factory.example.com",
        "factory_host_user=root",
        "factory_host_port=22",
        f"factory_host_known_hosts_b64={base64.b64encode(known_hosts.encode()).decode()}",
        "github_org=acme",
        "issued_at=2026-12-10T00:00:00Z",
    ]) + "\n"
    requests: list[tuple[str, dict[str, list[str]]]] = []
    token_requests: list[tuple[str, dict[str, list[str]]]] = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            if self.path.startswith("/api/device-access/installer.sh"):
                body = INSTALLER.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/plain")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_error(404)

        def do_POST(self):
            length = int(self.headers.get("content-length", "0"))
            form = parse_qs(self.rfile.read(length).decode())
            if self.path == "/api/device-access/device-token":
                token_requests.append((self.path, form))
                assert self.headers.get("authorization") == f"Bearer {client_token}"
                body = json.dumps({"token": "ghs_device_runtime", "expires_at": "2099-01-01T00:00:00Z"}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            requests.append((self.path, form))
            if self.path == "/api/device-access/bundle":
                certificate = (home / ".config" / "software-factory" / "enc.crt").read_text()
                rotated = bundle_lines.replace("{backend}", f"http://127.0.0.1:{self.server.server_port}")
                rotated = rotated.replace("github_org=acme", "github_org=rotated-org")
                payload = rotated.encode()
            elif self.path == "/api/device-access/install":
                certificate = form["certificate"][0]
                payload = bundle_lines.replace("{backend}", f"http://127.0.0.1:{self.server.server_port}").encode()
            else:
                self.send_error(404)
                return
            with tmp_cert_path(tmp_path) as cert_path, tmp_payload_path(tmp_path, payload) as payload_path, \
                    tmp_output_path(tmp_path) as output_path:
                cert_path.write_text(certificate)
                subprocess.run(
                    ["openssl", "smime", "-encrypt", "-aes-256-cbc", "-binary", "-outform", "PEM",
                     "-in", str(payload_path), "-out", str(output_path), str(cert_path)],
                    check=True, capture_output=True,
                )
                body = output_path.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "application/x-pem-file")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    env = {
        **os.environ,
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(home / ".config"),
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
    }
    result = subprocess.run(
        ["sh", str(INSTALLER), "install", "--backend", f"http://127.0.0.1:{server.server_port}",
         "--device", device_id, "--token", "install-token"],
        env=env, capture_output=True, text=True, timeout=90,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert "__SF_DEVICE_INSTALLED__ installed" in result.stdout
    assert f"__SF_DEVICE_STATUS__device_id={device_id}" in result.stdout
    assert "__SF_DEVICE_STATUS__factory_host=ok" in result.stdout
    assert "__SF_DEVICE_STATUS__github=ok" in result.stdout
    assert "ghs_device_runtime" not in result.stdout
    assert requests and requests[0][0] == "/api/device-access/install"
    assert requests[0][1]["device_id"] == [device_id]
    assert requests[0][1]["ssh_public_key"][0].startswith("ssh-ed25519 ")
    assert token_requests and token_requests[0][1]["device_id"] == [device_id]

    config = home / ".config" / "software-factory"
    assert (config / "github_org").read_text().strip() == "acme"
    assert not (config / "github_token").exists()
    assert not (config / "git-credentials").exists()
    assert client_token in (config / "device.env").read_text()
    helper = config / "git-credential-device"
    assert helper.is_file() and os.access(helper, os.X_OK)
    assert (home / ".ssh" / "software-factory_known_hosts").read_text() == known_hosts
    ssh_config = (home / ".ssh" / "config").read_text()
    assert "Host factory-host" in ssh_config
    assert "HostName factory.example.com" in ssh_config
    assert "StrictHostKeyChecking yes" in ssh_config
    profile = (home / ".profile").read_text()
    assert "BEGIN software-factory trusted device" in profile
    assert "GH_TOKEN" in profile and "github-token" in profile
    assert "github_token" not in profile or "GitHub token" in profile
    agent = home / ".local" / "bin" / "software-factory-device"
    assert agent.is_file() and os.access(agent, os.X_OK)

    git_helper = subprocess.run(
        ["git", "config", "--global", "--get-all", "credential.https://github.com.helper"],
        env=env, capture_output=True, text=True,
    )
    assert str(helper) in git_helper.stdout

    credential = subprocess.run(
        [str(helper), "get"],
        env=env, capture_output=True, text=True, timeout=30,
    )
    assert credential.returncode == 0, credential.stderr
    assert "username=x-access-token" in credential.stdout
    assert "password=ghs_device_runtime" in credential.stdout

    status = subprocess.run(
        [str(agent), "status"],
        env=env, capture_output=True, text=True, timeout=30,
    )
    assert "installed=yes" in status.stdout
    assert f"__SF_DEVICE_STATUS__device_id={device_id}" in status.stdout
    assert "__SF_DEVICE_OK__ status" in status.stdout
    assert "ghs_device_runtime" not in status.stdout

    agent_text = agent.read_text()
    assert "run_status()" in agent_text
    assert "# Software Factory trusted-device installer" in agent_text
    agent.write_text(agent_text.replace("# Software Factory trusted-device installer", "# Stale trusted-device installer"))
    agent.chmod(0o755)

    refreshed = subprocess.run(
        [str(agent), "refresh"],
        env=env, capture_output=True, text=True, timeout=60,
    )
    assert refreshed.returncode == 0, refreshed.stdout + refreshed.stderr
    assert "__SF_DEVICE_REFRESHED__ refreshed" in refreshed.stdout
    assert (config / "github_org").read_text().strip() == "rotated-org"
    assert "# Software Factory trusted-device installer" in agent.read_text()
    assert any(path == "/api/device-access/bundle" for path, _ in requests)

    removed = subprocess.run(
        [str(agent), "remove"],
        env=env, capture_output=True, text=True, timeout=30,
    )
    assert "__SF_DEVICE_REMOVED__ removed" in removed.stdout
    assert not config.exists()
    assert not (home / ".ssh" / "software-factory_id_ed25519").exists()
    assert "factory-host" not in (home / ".ssh" / "config").read_text()
    helper_after = subprocess.run(
        ["git", "config", "--global", "--get-all", "credential.https://github.com.helper"],
        env=env, capture_output=True, text=True,
    )
    assert helper_after.stdout.strip() == ""
    server.shutdown()
    server.server_close()


class tmp_cert_path:
    def __init__(self, root):
        self.path = root / "device.crt"

    def __enter__(self):
        return self.path

    def __exit__(self, *args):
        self.path.unlink(missing_ok=True)


class tmp_payload_path:
    def __init__(self, root, payload):
        self.path = root / "bundle.env"
        self.payload = payload

    def __enter__(self):
        self.path.write_bytes(self.payload)
        return self.path

    def __exit__(self, *args):
        self.path.unlink(missing_ok=True)


class tmp_output_path:
    def __init__(self, root):
        self.path = root / "bundle.pem"

    def __enter__(self):
        return self.path

    def __exit__(self, *args):
        self.path.unlink(missing_ok=True)
