"""Non-root sandboxes (uid 1000) cannot inspect /root; unreadable root paths count as absent in regular checks."""

from __future__ import annotations

from copy import deepcopy
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def unreadable_root(monkeypatch):
    """Simulate a uid-1000 sandbox where every system path under /root raises PermissionError."""
    original_stat = Path.stat

    def denied_stat(self, *, follow_symlinks=True):
        text = str(self)
        under_root = text == "/root" or text.startswith("/root/")
        if under_root and not Path(text).is_relative_to(REPO_ROOT):
            raise PermissionError(13, "Permission denied", text)
        return original_stat(self, follow_symlinks=follow_symlinks)

    monkeypatch.setattr(Path, "stat", denied_stat)


def test_unreadable_root_env_is_absent_for_dotenv_and_factory_configuration(unreadable_root, monkeypatch, tmp_path):
    from sandbox import config
    from sandbox.apps import LaunchCoordinator
    from sandbox.scratchpad import resolve_github_context

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(config, "__file__", str(tmp_path / "checkout" / "sandboxes" / "sandbox" / "config.py"))
    monkeypatch.delenv("FACTORY_BACKEND_LOCAL", raising=False)
    for name in ("GH_TOKEN", "GITHUB_TOKEN", "GH_ORG_NAME", "AGE_PRIVATE_KEY", "SOPS_AGE_KEY", "MODAL_TOKENS"):
        monkeypatch.delenv(name, raising=False)

    assert config.parse_env_file("/root/.env") == {}
    assert config.resolve_dotenv_candidates() == []
    creds = config.resolve_factory_credentials(mutate_environ=False)
    assert creds.extra_env == {} and creds.gh_token is None
    assert resolve_github_context(org_name="acme", gh_token="token") == ("acme", "token")
    assert isinstance(LaunchCoordinator(store=object())._effective_env(), dict)


def test_unreadable_root_env_is_absent_for_project_environment_launcher_and_secrets(unreadable_root, monkeypatch, tmp_path):
    from sandbox import _launcher_secrets, launcher
    from sandbox.projects import _remote_store
    from sandbox import config

    monkeypatch.setattr(config, "__file__", str(tmp_path / "checkout" / "sandboxes" / "sandbox" / "config.py"))
    monkeypatch.delenv("FACTORY_BACKEND_LOCAL", raising=False)
    monkeypatch.setenv("HOST_MARKER", "kept")
    assert _remote_store._environment()["HOST_MARKER"] == "kept"

    monkeypatch.setattr(launcher, "resolve_factory_root", lambda: tmp_path)
    assert launcher.SandboxLauncher()._resolve_repo_root() == tmp_path

    monkeypatch.setattr("modal.Secret.from_dict", lambda raw: raw)
    secrets = _launcher_secrets.build_sandbox_secrets(Path("/root/.env"))
    assert isinstance(secrets.env, dict)


def test_unreadable_root_instruction_bundle_falls_through_to_checkout(unreadable_root):
    from sandbox.projects import _instructions

    status = _instructions.read_instruction_status()

    assert status.state == "compatible" and status.revision in _instructions.SUPPORTED_CONTRACTS
    assert Path(status.source) == REPO_ROOT / "sandboxes" / "shared" / "skills" / "contract.json"


def test_unreadable_root_script_dirs_are_absent_for_image_path_resolution(unreadable_root, tmp_path):
    from shared.image import _paths
    from shared.image._manifest import MANIFEST_PATH, Manifest
    from shared.yaml_loader import load_yaml_file

    missing = _paths._resolve_file("does-not-exist.sh", Path("/root/.scripts"), tmp_path)
    assert missing == Path("/root/.scripts") / "does-not-exist.sh"
    assert _paths._resolve_dir(Path("/root/.scripts"), tmp_path) == tmp_path

    data = deepcopy(load_yaml_file(MANIFEST_PATH))
    data["base"]["tools"][0]["source"] = "shared/does-not-exist.sh"
    with pytest.raises(ValidationError, match="source not found"):
        Manifest.model_validate(data)


def test_unreadable_root_login_and_opencode_files_are_absent(unreadable_root, monkeypatch):
    from shared import writing_model
    from sandbox.writing_model import WritingModelUnavailable
    from sandbox.writing_model import _opencode

    settings = {"providerInstances": {"codex": {"enabled": True}, "claudeAgent": {"enabled": True}}}
    codex = {"id": "codex-luna", "provider": "codex", "model": "gpt"}
    claude = {"id": "claude-haiku", "provider": "claudeAgent", "model": "claude"}
    assert writing_model.resolve_instance("codex-luna", codex, settings, {}) == (None, "Codex has no saved login")
    assert writing_model.resolve_instance("claude-haiku", claude, settings, {}) == (None, "Claude has no saved login")

    monkeypatch.delenv("OPENCODE_BIN", raising=False)
    monkeypatch.setenv("HOME", "/root")
    monkeypatch.setattr(_opencode.shutil, "which", lambda name: None)
    with pytest.raises(WritingModelUnavailable, match="not installed"):
        _opencode.resolve_opencode_binary()


def test_unreadable_root_key_and_profile_probes_are_absent(unreadable_root, monkeypatch):
    from sandbox import env_store, profiles

    monkeypatch.setattr(env_store, "DEFAULT_KEY_FILE", Path("/root/.config/sops/age/keys.txt"))
    monkeypatch.delenv("FACTORY_BACKEND_LOCAL", raising=False)
    for name in ("AGE_PRIVATE_KEY", "SOPS_AGE_KEY", "SOPS_AGE_KEY_FILE"):
        monkeypatch.delenv(name, raising=False)
    assert env_store._reads_factory_api_bundle(None) is True

    seen: dict[str, str] = {}

    def fake_run(cmd, **kwargs):
        seen.update(kwargs["env"])
        return SimpleNamespace(returncode=0, stdout="A=1\n", stderr="")

    monkeypatch.setattr(env_store.shutil, "which", lambda name: "/usr/bin/sops")
    monkeypatch.setattr(env_store.subprocess, "run", fake_run)
    assert env_store.decrypt_sops_payload("cipher") == "A=1\n"
    assert "SOPS_AGE_KEY_FILE" not in seen

    monkeypatch.setattr(profiles, "DEFAULT_CONFIG_PATH", Path("/root/.modal.toml"))
    for name in ("FACTORY_BACKEND_LOCAL", "MODAL_TOKENS", "MODAL_CONFIG_PATH"):
        monkeypatch.delenv(name, raising=False)
    assert profiles.load_profiles_config() == {}


def test_unreadable_root_t3_storage_and_target_dir_are_unknown_not_raised(unreadable_root, tmp_path):
    from shared import sandbox_context

    env = {"HOME": str(tmp_path), "PATH": "/usr/bin:/bin"}
    version = tmp_path / "version.json"
    version.write_text('{"target_dir": "/root/software-factory"}', encoding="utf-8")

    report = sandbox_context.gather(cwd=tmp_path, env=env, version_file=version)
    storage = report["persistence"]["t3_storage"]
    assert storage["present"] is None and storage["mounted"] is None
    assert "/root/.t3-storage (unknown)" in sandbox_context.format_context(report)
    assert report["repository"]["target_dir"] is None


def test_unreadable_root_config_dir_does_not_break_db_host_client_import(monkeypatch):
    import importlib
    from sandbox import db_host_client

    original_auth_error = db_host_client.ResourcePlaneAuthError
    original_stat = Path.stat
    original_home = os.environ.get("HOME")

    def denied_stat(self, *, follow_symlinks=True):
        text = str(self)
        if (text == "/root" or text.startswith("/root/")) and not Path(text).is_relative_to(REPO_ROOT):
            raise PermissionError(13, "Permission denied", text)
        return original_stat(self, follow_symlinks=follow_symlinks)

    monkeypatch.setenv("HOME", "/root")
    monkeypatch.setattr(Path, "stat", denied_stat)
    try:
        reloaded = importlib.reload(db_host_client)
        assert reloaded.DEFAULT_CONFIG_DIR == Path("/root/.config/db-host")
    finally:
        monkeypatch.setattr(Path, "stat", original_stat)
        if original_home is None:
            monkeypatch.delenv("HOME", raising=False)
        else:
            monkeypatch.setenv("HOME", original_home)
        reloaded = importlib.reload(db_host_client)
        reloaded.ResourcePlaneAuthError = original_auth_error
