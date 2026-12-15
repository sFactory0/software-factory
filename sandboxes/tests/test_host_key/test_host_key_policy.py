"""Deployment jobs use their snapshot pin and always build strict SSH commands."""

from pathlib import Path

import pytest

from host_key_support import HOST, known_hosts_line
from sandbox._infra_helpers import VpsSshConfig, build_ssh_cmd
from sandbox.host_key import (FACTORY_HOST_KNOWN_HOSTS, HostKeyNotPinned, known_hosts_path,
                              pin_for_snapshot, write_job_known_hosts)
from sandbox.host_key._known_hosts import write_local

CONFIG = VpsSshConfig(host=HOST, key_path=Path("/key"), user="admin", port=2222)
PIN = known_hosts_line(HOST, "ssh-ed25519", 17, 2222) + "\n"


def test_commands_always_use_strict_verification_and_a_dedicated_file():
    pinned_factory_host = write_local(PIN, known_hosts_path())
    cmd = build_ssh_cmd(CONFIG, "uptime")
    assert "StrictHostKeyChecking=yes" in cmd
    assert f"UserKnownHostsFile={pinned_factory_host}" in cmd
    assert "GlobalKnownHostsFile=/dev/null" in cmd
    assert "accept-new" not in " ".join(cmd)


def test_refresh_pin_reader_copies_only_the_configured_host_and_port():
    other = known_hosts_line("other.test", "ssh-ed25519", 8) + "\n"
    write_local(other + PIN, known_hosts_path())
    assert pin_for_snapshot(CONFIG) == PIN


def test_job_materializes_snapshot_pin_with_private_permissions(monkeypatch, tmp_path):
    monkeypatch.setenv("FACTORY_DEPLOYMENT_HOST", "1")
    values = {"FACTORY_HOST_SSH_HOST": HOST, "FACTORY_HOST_SSH_PORT": "2222", FACTORY_HOST_KNOWN_HOSTS: PIN}
    known_hosts = write_job_known_hosts(values, tmp_path / "job" / "known_hosts")
    monkeypatch.setenv("FACTORY_DEPLOYMENT_KNOWN_HOSTS_FILE", str(known_hosts))
    cmd = build_ssh_cmd(CONFIG)
    assert known_hosts.read_text() == PIN
    assert known_hosts.stat().st_mode & 0o777 == 0o600
    assert "StrictHostKeyChecking=yes" in cmd
    assert f"UserKnownHostsFile={known_hosts}" in cmd


def test_missing_or_wrong_target_snapshot_pin_fails_with_host_pin_guidance(tmp_path):
    with pytest.raises(HostKeyNotPinned, match="modal-sandbox host pin"):
        write_job_known_hosts({"FACTORY_HOST_SSH_HOST": HOST, "FACTORY_HOST_SSH_PORT": "2222"},
                              tmp_path / "known_hosts")


def test_legacy_snapshot_names_still_materialize_the_pin(tmp_path):
    known_hosts = write_job_known_hosts(
        {"RESOURCE_PLANE_SSH_HOST": HOST, "RESOURCE_PLANE_SSH_PORT": "2222", FACTORY_HOST_KNOWN_HOSTS: PIN},
        tmp_path / "known_hosts",
    )
    assert known_hosts.read_text() == PIN


def test_snapshot_pin_is_never_replaced_from_a_new_key(monkeypatch, tmp_path):
    known_hosts = write_job_known_hosts(
        {"FACTORY_HOST_SSH_HOST": HOST, "FACTORY_HOST_SSH_PORT": "2222", FACTORY_HOST_KNOWN_HOSTS: PIN},
        tmp_path / "known_hosts",
    )
    monkeypatch.setenv("FACTORY_DEPLOYMENT_HOST", "1")
    monkeypatch.setenv("FACTORY_DEPLOYMENT_KNOWN_HOSTS_FILE", str(known_hosts))
    before = known_hosts.read_bytes()
    cmd = build_ssh_cmd(CONFIG)
    assert "StrictHostKeyChecking=yes" in cmd
    assert known_hosts.read_bytes() == before
