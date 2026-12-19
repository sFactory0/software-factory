"""The Factory Host connection: probe, verify, activate, scope, and delivery (ADR 0185)."""

import base64
import json

import pytest
from fastapi.testclient import TestClient

from sandbox import host_config, host_ssh
from sandbox.apps._store import FactoryStateStore, set_default_store
from sandbox.host_config import _factory_host
from sandbox.host_key._scan import ScannedKey
from sandbox.host_key._known_hosts import lines_for
from sandbox.infra_deploy import resolve_vps_ssh_config
from sandbox.web import create_app

pytestmark = pytest.mark.slow_sandbox


HOST = "factory.example.com"
KEYS = [ScannedKey("ssh-ed25519", base64.b64encode(b"\x00\x00\x00\x0bssh-ed25519" + b"x" * 32).decode())]
PRIVATE_KEY = "-----BEGIN OPENSSH PRIVATE KEY-----\nZmFrZQ==\n-----END OPENSSH PRIVATE KEY-----\n"


@pytest.fixture
def config(tmp_path, monkeypatch):
    store = FactoryStateStore(tmp_path / "state")
    set_default_store(store)
    monkeypatch.setenv("FACTORY_BACKEND_LOCAL", "1")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    for variable in (*host_ssh.ALL_NAMES, "FACTORY_HOST_KNOWN_HOSTS"):
        monkeypatch.delenv(variable, raising=False)
    yield host_config.HostConfig(store)
    set_default_store(None)


def activate(config, *, host=HOST, user="root", port=22, keys=None, verify=None, sync=None, private_key=PRIVATE_KEY, use_project_store_key=False, load_bundle=None):
    keys = keys or KEYS
    calls = []
    result = _factory_host.activate(
        host, user, port, [key.fingerprint for key in keys], private_key,
        config=config,
        scan=lambda _host, _port: keys,
        verify=verify or (lambda *args: calls.append(args)),
        sync=sync or (lambda connection: {"synced": True, "state": "synced", "detail": "ok"}),
        use_project_store_key=use_project_store_key,
        load_bundle=load_bundle,
    )
    return result, calls


def bundle(*, host=HOST, user=None, port=None, key=PRIVATE_KEY, extra="", legacy=False):
    host_name = "RESOURCE_PLANE_SSH_HOST" if legacy else host_ssh.HOST
    key_name = "RESOURCE_PLANE_SSH_KEY" if legacy else host_ssh.KEY
    user_name = "RESOURCE_PLANE_SSH_USER" if legacy else host_ssh.USER
    port_name = "RESOURCE_PLANE_SSH_PORT" if legacy else host_ssh.PORT
    lines = [f"{host_name}={host}", f"{key_name}=.secrets/resource_plane_ssh"]
    if user is not None:
        lines.append(f"{user_name}={user}")
    if port is not None:
        lines.append(f"{port_name}={port}")
    return {
        "env_map_content": "default.env=.env\nresource_plane_ssh=.secrets/resource_plane_ssh\n",
        "mappings": [("default.env", ".env"), ("resource_plane_ssh", ".secrets/resource_plane_ssh")],
        "files": {"default.env": "\n".join(lines) + "\n" + extra, "resource_plane_ssh": key},
    }


def test_activation_stores_only_the_confirmed_keys_and_never_returns_the_key(config):
    result, calls = activate(config)
    assert result["item"]["configured"] is True and result["deployment"]["synced"] is True
    assert len(calls) == 1 and calls[0][3] == PRIVATE_KEY.strip() + "\n"
    assert PRIVATE_KEY.strip() not in json.dumps(result)
    saved = _factory_host.load(config)
    assert saved and saved.host == HOST and {key.fingerprint for key in saved.keys} == {key.fingerprint for key in KEYS}
    assert PRIVATE_KEY.strip() not in json.dumps(_factory_host.view(config))


def test_a_failed_verification_keeps_the_previous_connection(config):
    activate(config)
    before = _factory_host.load(config)
    changed = [ScannedKey("ssh-ed25519", base64.b64encode(b"\x00\x00\x00\x0bssh-ed25519" + b"y" * 32).decode())]
    with pytest.raises(host_config.Rejected, match="SSH"):
        activate(config, host="other.example.com", keys=changed,
                 verify=lambda *args: (_ for _ in ()).throw(host_config.Rejected("SSH verification failed: denied")))
    assert _factory_host.load(config) == before


def test_a_changed_fingerprint_is_refused_before_verification(config):
    def fail(*args):
        raise AssertionError("verification must not run")

    with pytest.raises(host_config.Rejected, match="fingerprint changed"):
        _factory_host.activate(
            HOST, "root", 22, ["SHA256:not-the-same"], PRIVATE_KEY, config=config,
            scan=lambda *_: KEYS, verify=fail, sync=lambda _: {},
        )
    assert _factory_host.load(config) is None


def test_a_replacement_keeps_the_saved_key_when_none_is_pasted(config):
    activate(config)
    result, calls = activate(config, private_key="")
    assert result["item"]["configured"] is True and calls[0][3] == PRIVATE_KEY.strip() + "\n"


def test_the_launch_scope_delivers_only_to_the_factory_repository(config):
    activate(config)
    identity = "example-org/software-factory"
    factory = {"KEPT": "yes", "RESOURCE_PLANE_SSH_HOST": "legacy-stale"}
    _factory_host.apply_launch_secrets(factory, identity, identity)
    assert factory[host_ssh.HOST] == HOST
    assert factory[host_ssh.PRIVATE_KEY] == PRIVATE_KEY
    assert lines_for(factory["FACTORY_HOST_KNOWN_HOSTS"], HOST, 22)
    assert "RESOURCE_PLANE_SSH_HOST" not in factory
    for target in ("example-org/my-project", "other-org/software-factory"):
        project = {
            host_ssh.HOST: "stale", host_ssh.PRIVATE_KEY: "stale",
            "RESOURCE_PLANE_SSH_HOST": "stale-legacy", "DEPLOYMENT_HOST_SSH_KEY": "stale-legacy",
        }
        _factory_host.apply_launch_secrets(project, target, identity)
        assert all("SSH" not in key for key in project)


def test_only_a_delivered_connection_counts_as_factory_host_access():
    assert _factory_host.factory_host_delivered({
        host_ssh.HOST: HOST, host_ssh.PRIVATE_KEY: PRIVATE_KEY,
    })
    assert _factory_host.factory_host_delivered({
        "RESOURCE_PLANE_SSH_HOST": HOST, "RESOURCE_PLANE_SSH_PRIVATE_KEY": PRIVATE_KEY,
    })
    assert not _factory_host.factory_host_delivered({host_ssh.HOST: HOST})
    assert not _factory_host.factory_host_delivered({host_ssh.KEY: "/a/path"})


def test_the_saved_connection_outranks_the_bootstrap_environment(config, monkeypatch):
    monkeypatch.setenv(host_ssh.HOST, "stale.example.com")
    monkeypatch.setenv(host_ssh.KEY, "/does/not/exist")
    activate(config)
    resolved = resolve_vps_ssh_config()
    assert resolved.host == HOST and resolved.port == 22 and resolved.key_path.read_text() == PRIVATE_KEY


def test_the_saved_pin_is_materialized_for_strict_ssh(config):
    activate(config)
    from sandbox.host_key._resolve import ensure_known_hosts

    class Target:
        host, port = HOST, 22

    pinned = ensure_known_hosts(Target())
    assert lines_for(pinned.read_text(), HOST, 22)
    from sandbox.host_key import pin_status

    assert pin_status(HOST, 22).state == "connection"


def test_the_dashboard_view_hides_the_key_and_shows_the_bootstrap_until_one_is_saved(config, monkeypatch):
    monkeypatch.setenv(host_ssh.HOST, "bootstrap.example.com")
    monkeypatch.setenv(host_ssh.USER, "deploy")
    before = _factory_host.view(config)
    assert before["source"] == "bootstrap" and before["host"] == "bootstrap.example.com" and before["private_key_hint"] is None
    activate(config)
    after = _factory_host.view(config)
    assert after["source"] == "saved" and after["private_key_hint"].startswith("…")
    assert PRIVATE_KEY.strip() not in json.dumps(after)


def test_the_candidate_loads_host_user_port_and_masks_the_key():
    result = _factory_host.candidate(load_bundle=lambda: bundle(
        host="candidate.example.com", user="deploy", port="2222",
        extra="UNRELATED_SECRET=do-not-return\n",
    ))
    assert result["source"] == "project-store"
    assert result["host"] == "candidate.example.com" and result["user"] == "deploy" and result["port"] == "2222"
    assert result["key_available"] is True and result["private_key_hint"].startswith("…")
    assert not result["private_key_hint"].endswith("---") and "BEGIN" not in result["private_key_hint"]
    assert result["warning"] is None
    assert PRIVATE_KEY.strip() not in json.dumps(result)
    assert "do-not-return" not in json.dumps(result)


def test_the_candidate_defaults_to_root_and_port_22_and_reports_a_missing_key():
    result = _factory_host.candidate(load_bundle=lambda: bundle(key=""))
    assert result["user"] == "root" and result["port"] == "22"
    assert result["key_available"] is False and result["private_key_hint"] is None
    assert "Paste a key" in result["warning"]


def test_the_candidate_reads_legacy_environment_names_during_migration():
    result = _factory_host.candidate(load_bundle=lambda: bundle(
        host="legacy.example.com", user="deploy", port="2200", legacy=True,
    ))
    assert (result["host"], result["user"], result["port"]) == ("legacy.example.com", "deploy", "2200")
    assert result["key_available"] is True


def test_the_candidate_refuses_a_missing_project_environment():
    with pytest.raises(host_config.Rejected, match="no software-factory environment"):
        _factory_host.candidate(load_bundle=lambda: None)


def test_activation_uses_the_project_store_key_only_for_the_loaded_host(config):
    result, calls = activate(config, private_key="", use_project_store_key=True, load_bundle=lambda: bundle())
    assert result["item"]["configured"] is True
    assert calls and calls[0][3] == PRIVATE_KEY.strip() + "\n"
    assert PRIVATE_KEY.strip() not in json.dumps(result)


def test_activation_refuses_the_project_store_key_for_a_different_host(config):
    with pytest.raises(host_config.Rejected, match="Paste a key"):
        activate(
            config, host="other.example.com", private_key="", use_project_store_key=True,
            load_bundle=lambda: bundle(host=HOST),
        )


def test_activation_refuses_a_missing_project_store_key(config):
    with pytest.raises(host_config.Rejected, match="no readable private key"):
        activate(config, private_key="", use_project_store_key=True, load_bundle=lambda: bundle(key=""))


def test_activation_refuses_a_pasted_key_and_the_project_store_key_together(config):
    with pytest.raises(host_config.Rejected, match="either"):
        activate(config, private_key=PRIVATE_KEY, use_project_store_key=True, load_bundle=lambda: bundle())


@pytest.fixture
def client(config, monkeypatch):
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "private-password")
    monkeypatch.delenv("FACTORY_MAINTENANCE_TRACKING", raising=False)
    with TestClient(create_app()) as client:
        client.auth = ("operator", "private-password")
        yield client


def test_the_routes_require_auth_and_never_echo_the_private_key(client, monkeypatch):
    client.auth = None
    assert client.get("/api/factory-host").status_code == 401
    client.auth = ("operator", "private-password")
    monkeypatch.setattr("sandbox.host_key._scan.scan_host_keys", lambda *args, **kwargs: KEYS)
    probe = client.post("/api/factory-host/probe", json={"host": HOST, "port": 22})
    assert probe.status_code == 200 and probe.json()["keys"][0]["fingerprint"] == KEYS[0].fingerprint
    monkeypatch.setattr(_factory_host, "verify_ssh", lambda *args: None)
    monkeypatch.setattr(_factory_host, "sync_deployment", lambda connection: {"synced": True, "state": "synced", "detail": "ok"})
    saved = client.post("/api/factory-host/activate", json={
        "host": HOST, "user": "root", "port": 22, "private_key": PRIVATE_KEY,
        "fingerprints": [KEYS[0].fingerprint],
    })
    assert saved.status_code == 200 and saved.json()["item"]["configured"] is True
    assert "ZmFrZQ" not in saved.text
    listing = client.get("/api/factory-host")
    assert listing.json()["configured"] is True and "ZmFrZQ" not in listing.text


def test_the_candidate_route_returns_no_key(client, monkeypatch):
    client.auth = None
    assert client.get("/api/factory-host/candidate").status_code == 401
    client.auth = ("operator", "private-password")
    monkeypatch.setattr(_factory_host, "_project_store_bundle", lambda: bundle())
    candidate = client.get("/api/factory-host/candidate")
    assert candidate.status_code == 200
    assert candidate.json()["host"] == HOST and candidate.json()["key_available"] is True
    assert PRIVATE_KEY.strip() not in candidate.text and "ZmFrZQ" not in candidate.text


def test_activation_can_use_the_candidate_key(client, monkeypatch):
    monkeypatch.setattr(_factory_host, "_project_store_bundle", lambda: bundle())
    monkeypatch.setattr("sandbox.host_key._scan.scan_host_keys", lambda *args, **kwargs: KEYS)
    monkeypatch.setattr(_factory_host, "verify_ssh", lambda *args: None)
    monkeypatch.setattr(_factory_host, "sync_deployment", lambda connection: {"synced": True, "state": "synced", "detail": "ok"})
    saved = client.post("/api/factory-host/activate", json={
        "host": HOST, "user": "root", "port": 22,
        "fingerprints": [KEYS[0].fingerprint], "use_project_store_key": True,
    })
    assert saved.status_code == 200 and saved.json()["item"]["configured"] is True
    assert PRIVATE_KEY.strip() not in saved.text and "ZmFrZQ" not in saved.text


def test_the_routes_report_a_refusal_and_keep_the_connection(client, monkeypatch):
    monkeypatch.setattr("sandbox.host_key._scan.scan_host_keys", lambda *args, **kwargs: KEYS)
    monkeypatch.setattr(_factory_host, "verify_ssh", lambda *args: None)
    monkeypatch.setattr(_factory_host, "sync_deployment", lambda connection: {"synced": True, "state": "synced", "detail": "ok"})
    client.post("/api/factory-host/activate", json={
        "host": HOST, "user": "root", "port": 22, "private_key": PRIVATE_KEY,
        "fingerprints": [KEYS[0].fingerprint],
    })
    monkeypatch.setattr(_factory_host, "verify_ssh", lambda *args: (_ for _ in ()).throw(host_config.Rejected("SSH verification failed: denied")))
    failed = client.post("/api/factory-host/activate", json={
        "host": "other.example.com", "user": "root", "port": 22, "private_key": PRIVATE_KEY,
        "fingerprints": [KEYS[0].fingerprint],
    })
    assert failed.status_code == 422 and "denied" in failed.json()["detail"]
    assert client.get("/api/factory-host").json()["host"] == HOST


def test_deployment_sync_sends_the_connection_and_reports_a_refusal(config, monkeypatch):
    from sandbox.host_config._factory_host import Connection, HostKey, sync_deployment

    monkeypatch.setenv("DEPLOYMENT_BACKEND_URL", "http://deployment-backend-api:8000")
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "secret")
    connection = Connection(host=HOST, user="root", port=22, private_key=PRIVATE_KEY, keys=[
        HostKey(key_type=KEYS[0].key_type, public_key=KEYS[0].key, fingerprint=KEYS[0].fingerprint),
    ])
    seen = {}

    class Response:
        status_code = 200

        def json(self):
            return {"config_id": "factory-config-new"}

    def post(url, **kwargs):
        seen.update(url=url, **kwargs)
        return Response()

    assert sync_deployment(connection, post=post)["synced"] is True
    assert seen["url"].endswith("/api/config/connection")
    assert seen["auth"] == ("operator", "secret")
    assert seen["json"]["private_key"] == PRIVATE_KEY
    assert lines_for(seen["json"]["known_hosts"], HOST, 22)
    assert "known_hosts" in seen["json"] and "host" in seen["json"]

    class Refused(Response):
        status_code = 409

        def json(self):
            return {"detail": "Deployment configuration has not been activated"}

    result = sync_deployment(connection, post=lambda *a, **kw: Refused())
    assert result["synced"] is False and result["state"] == "refused" and "not been activated" in result["detail"]
