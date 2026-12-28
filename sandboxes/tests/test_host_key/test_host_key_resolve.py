"""The pinned known_hosts file: materialized from the store, never silently refreshed, and the messages that stop a command."""

import os
import stat
import subprocess
from unittest.mock import patch

import pytest

from host_key_support import FakeStore, HOST, known_hosts_line, make_key, unreachable_store
from sandbox import host_key
from sandbox._infra_helpers import VpsSshConfig, build_ssh_cmd
from sandbox.host_key import _store
from sandbox.host_key._known_hosts import config_dir, fingerprint, known_hosts_path, merged_text
from sandbox.infra_deploy import check_ssh_connection

pytestmark = pytest.mark.slow_sandbox

CONFIG = VpsSshConfig(host=HOST, key_path=__import__("pathlib").Path("/k"), port=2222)
PINNED = known_hosts_line(HOST, "ssh-ed25519", 1, 2222) + "\n"
REAL_OPEN_STORE = _store.open_store  # captured before conftest's autouse fixture replaces it


def use_store(monkeypatch, store):
    monkeypatch.setattr(_store, "open_store", lambda: store)
    return store


def mode(path):
    return stat.S_IMODE(os.stat(path).st_mode)


def test_known_hosts_lives_under_xdg_config_home_else_dot_config(tmp_path, monkeypatch):
    assert config_dir() == tmp_path / "xdg" / "software-factory"
    monkeypatch.delenv("XDG_CONFIG_HOME")
    assert known_hosts_path() == tmp_path / "home" / ".config" / "software-factory" / "known_hosts"


def test_missing_local_file_is_filled_from_the_store_with_private_modes(monkeypatch):
    store = use_store(monkeypatch, FakeStore(PINNED))
    path = host_key.ensure_known_hosts(CONFIG)
    assert path == known_hosts_path()
    assert path.read_text() == PINNED
    assert mode(path) == 0o600
    assert mode(path.parent) == 0o700
    assert store.reads == 1 and store.writes == []


def test_a_local_pin_is_used_without_asking_the_store(monkeypatch):
    use_store(monkeypatch, FakeStore(None, fail_read=AssertionError("the store must not be read")))
    known_hosts_path().parent.mkdir(parents=True)
    known_hosts_path().write_text(PINNED)
    assert host_key.ensure_known_hosts(CONFIG) == known_hosts_path()


def test_a_local_file_without_this_host_is_refreshed_from_the_store(monkeypatch):
    use_store(monkeypatch, FakeStore(PINNED))
    known_hosts_path().parent.mkdir(parents=True)
    known_hosts_path().write_text(known_hosts_line("other.test", "ssh-ed25519", 9) + "\n")
    host_key.ensure_known_hosts(CONFIG)
    assert known_hosts_path().read_text() == PINNED


def test_nothing_pinned_stops_before_connecting_and_names_the_command(monkeypatch):
    use_store(monkeypatch, FakeStore(None))
    with pytest.raises(host_key.HostKeyNotPinned) as raised:
        host_key.ensure_known_hosts(CONFIG)
    assert "modal-sandbox host pin" in str(raised.value)
    assert f"{HOST}:2222" in str(raised.value)
    assert not known_hosts_path().exists()


def test_a_store_without_this_host_counts_as_unpinned(monkeypatch):
    use_store(monkeypatch, FakeStore(known_hosts_line("other.test", "ssh-ed25519", 9) + "\n"))
    with pytest.raises(host_key.HostKeyNotPinned):
        host_key.ensure_known_hosts(CONFIG)


def test_a_key_pinned_for_another_port_is_named_in_the_message(monkeypatch):
    use_store(monkeypatch, FakeStore(known_hosts_line(HOST, "ssh-ed25519", 1) + "\n"))
    with pytest.raises(host_key.HostKeyNotPinned) as raised:
        host_key.ensure_known_hosts(CONFIG)
    message = str(raised.value)
    assert f"checked host {HOST}, port 2222" in message and "port 22," in message and "per host and port" in message


def test_an_unconfigured_store_names_the_settings_to_set(monkeypatch):
    monkeypatch.setattr("sandbox.host_key._store.resolve_factory_endpoint", lambda extra=None: "")
    monkeypatch.setattr("sandbox.host_key._store.resolve_web_ui_credentials", lambda **kwargs: {})
    with pytest.raises(_store.StoreNotConfigured) as raised:
        REAL_OPEN_STORE()  # the real function, captured before the autouse fixture replaced it
    assert "WEB_UI_USERNAME" in str(raised.value) and "APPS_BASE_DOMAIN" in str(raised.value) and ".env" in str(raised.value)


def test_an_unreachable_store_says_so_instead_of_unpinned(monkeypatch):
    use_store(monkeypatch, unreachable_store())
    with pytest.raises(host_key.HostKeyStoreUnreachable) as raised:
        host_key.ensure_known_hosts(CONFIG)
    message = str(raised.value)
    assert "Factory Config Store" in message and "WEB_UI_USERNAME" in message
    assert "is not pinned" not in message


def test_no_token_says_the_store_needs_one(monkeypatch):
    def not_configured():
        raise _store.StoreNotConfigured("the Factory Config Store needs WEB_UI_USERNAME, which is not set")

    monkeypatch.setattr(_store, "open_store", not_configured)
    with pytest.raises(host_key.HostKeyStoreUnreachable) as raised:
        host_key.ensure_known_hosts(CONFIG)
    assert "needs WEB_UI_USERNAME" in str(raised.value)
    assert "is not pinned" not in str(raised.value)


def test_a_changed_key_is_explained_and_the_pin_is_not_refreshed(monkeypatch):
    other_key = known_hosts_line(HOST, "ssh-ed25519", 7, 2222) + "\n"
    store = use_store(monkeypatch, FakeStore(other_key))  # the store holds a different key than the local pin
    known_hosts_path().parent.mkdir(parents=True)
    known_hosts_path().write_text(PINNED)
    assert host_key.ensure_known_hosts(CONFIG) == known_hosts_path()
    assert known_hosts_path().read_text() == PINNED and store.reads == 0
    message = host_key.explain_ssh_failure(
        "@@@ WARNING: REMOTE HOST IDENTIFICATION HAS CHANGED! @@@\nHost key verification failed.", HOST, 2222)
    assert "changed" in message
    assert "rebuilt" in message and "intercepting" in message
    assert "modal-sandbox host pin" in message and "another way" in message
    assert known_hosts_path().read_text() == PINNED


def test_ssh_stderr_that_is_not_about_the_key_is_not_explained():
    assert host_key.explain_ssh_failure("ssh: connect to host x port 22: Connection refused", HOST, 22) is None


def test_build_ssh_cmd_carries_strict_options_and_the_dedicated_file(monkeypatch):
    use_store(monkeypatch, FakeStore(PINNED))
    cmd = build_ssh_cmd(CONFIG, "uptime")
    assert cmd[:5] == ["ssh", "-p", "2222", "-i", "/k"]
    assert "StrictHostKeyChecking=yes" in cmd
    assert f"UserKnownHostsFile={known_hosts_path()}" in cmd
    assert "GlobalKnownHostsFile=/dev/null" in cmd
    assert cmd[-2:] == [f"root@{HOST}", "uptime"]
    assert cmd.index("StrictHostKeyChecking=yes") < cmd.index(f"root@{HOST}")
    assert "accept-new" not in " ".join(cmd) and "StrictHostKeyChecking=no" not in " ".join(cmd)


def test_build_ssh_cmd_raises_before_returning_a_command_when_unpinned(monkeypatch):
    use_store(monkeypatch, FakeStore(None))
    with pytest.raises(host_key.HostKeyError):
        build_ssh_cmd(CONFIG, "uptime")


def test_a_path_with_spaces_is_quoted_for_ssh(tmp_path, monkeypatch):
    spaced = tmp_path / "my config"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(spaced))
    use_store(monkeypatch, FakeStore(PINNED))
    cmd = build_ssh_cmd(CONFIG)
    assert f'UserKnownHostsFile="{spaced}/software-factory/known_hosts"' in cmd


def test_check_ssh_connection_unpinned_prints_the_message_and_never_runs_ssh(monkeypatch, capsys):
    use_store(monkeypatch, FakeStore(None))
    with patch("subprocess.run") as run:
        assert check_ssh_connection(CONFIG) is False
    run.assert_not_called()
    assert "modal-sandbox host pin" in capsys.readouterr().err


def test_check_ssh_connection_explains_a_refused_key(monkeypatch, capsys):
    use_store(monkeypatch, FakeStore(PINNED))
    refused = subprocess.CompletedProcess([], 255, stdout="", stderr="WARNING: REMOTE HOST IDENTIFICATION HAS CHANGED!\n")
    with patch("subprocess.run", return_value=refused):
        assert check_ssh_connection(CONFIG) is False
    err = capsys.readouterr().err
    assert "changed" in err and "modal-sandbox host pin" in err


def test_pin_status_reports_where_the_pin_came_from(monkeypatch):
    use_store(monkeypatch, FakeStore(PINNED))
    assert host_key.pin_status(HOST, 2222).state == "store"
    assert not known_hosts_path().exists()  # a status check never writes
    host_key.ensure_known_hosts(CONFIG)
    assert host_key.pin_status(HOST, 2222).state == "local"
    use_store(monkeypatch, FakeStore(None))
    assert host_key.pin_status("never.pinned.test", 22).state == "unpinned"
    use_store(monkeypatch, unreachable_store())
    status = host_key.pin_status("never.pinned.test", 22)
    assert status.state == "unreachable" and "Factory Config Store" in status.detail


def test_merge_replaces_only_this_hosts_lines():
    existing = known_hosts_line("a.test", "ssh-ed25519", 1) + "\n" + known_hosts_line(HOST, "ssh-rsa", 2, 2222) + "\n"
    merged = merged_text(existing, HOST, 2222, [("ssh-ed25519", make_key("ssh-ed25519", 5))])
    assert merged.splitlines() == [known_hosts_line("a.test", "ssh-ed25519", 1), known_hosts_line(HOST, "ssh-ed25519", 5, 2222)]


def test_fingerprint_matches_openssh_format():
    import base64, hashlib
    key = make_key("ssh-ed25519", 4)
    expected = "SHA256:" + base64.b64encode(hashlib.sha256(base64.b64decode(key)).digest()).decode().rstrip("=")
    assert fingerprint(key) == expected and "=" not in expected
