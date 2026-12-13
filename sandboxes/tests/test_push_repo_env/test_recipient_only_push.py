"""push-repo-env encrypts with the public recipient alone; no private key is needed (ADR 0208)."""

from __future__ import annotations

import shutil
from pathlib import Path
from unittest.mock import Mock

import pytest
from pyrage.x25519 import Identity

from sandbox.env_store import decrypt_sops_payload
from scripts.push_repo_env import push_repo_env

pytestmark = pytest.mark.skipif(shutil.which("sops") is None, reason="the sops command is not installed")

PRIVATE_KEY_NAMES = ("AGE_PRIVATE_KEY", "SOPS_AGE_KEY", "SOPS_AGE_KEY_FILE")
RECIPIENT_NAMES = ("AGE_RECIPIENT", "SOPS_AGE_RECIPIENT")
SOURCE = "API_KEY=fake-value-123\n"


def _repo(tmp_path: Path) -> Path:
    repo = tmp_path / "my-app"
    repo.mkdir()
    (repo / ".env").write_text(SOURCE, encoding="utf-8")
    return repo


def _push(repo: Path, commit: Mock):
    return push_repo_env(
        repo_dir=repo,
        env_file=repo / ".env",
        repo_name="my-app",
        org_name="example-org",
        gh_token="unused",
        commit_fn=commit,
        fetch_fn=lambda *args, **kwargs: None,
    )


def test_push_with_the_public_recipient_alone_writes_ciphertext_the_private_key_decrypts(tmp_path, monkeypatch):
    identity = Identity.generate()
    monkeypatch.setenv("AGE_RECIPIENT", str(identity.to_public()))
    for name in PRIVATE_KEY_NAMES:
        monkeypatch.delenv(name, raising=False)
    commit = Mock(return_value="commit-sha")

    result = _push(_repo(tmp_path), commit)

    assert result.success, result.message
    written = {call.kwargs["path"]: call.kwargs["content_bytes"] for call in commit.call_args_list}
    ciphertext = written["env/my-app/default.env"].decode("utf-8")
    assert SOURCE.strip() not in ciphertext
    assert decrypt_sops_payload(ciphertext, age_private_key=str(identity), target_filename="default.env") == SOURCE


def test_push_without_a_recipient_or_a_private_key_fails_with_a_clear_message(tmp_path, monkeypatch):
    for name in RECIPIENT_NAMES + PRIVATE_KEY_NAMES:
        monkeypatch.delenv(name, raising=False)
    commit = Mock()

    result = _push(_repo(tmp_path), commit)

    assert result.success is False
    assert "Age recipient not configured" in result.message
    assert "AGE_RECIPIENT" in result.message
    commit.assert_not_called()
