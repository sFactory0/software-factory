"""The staging file has its own key, independent of global Age settings."""

from __future__ import annotations

import pytest
import pyrage
from pyrage.x25519 import Identity, Recipient

from sandbox.config_store import CentralConfigStore
from sandbox.staging_env import StagingEnvError, read_staging_env, write_staging_env

from .conftest import OWNER, REPO


def identity():
    return Identity.generate()


@pytest.fixture
def keys(monkeypatch):
    staging, default = identity(), identity()
    monkeypatch.setenv("STAGING_AGE_PRIVATE_KEY", str(staging))
    monkeypatch.setenv("AGE_PRIVATE_KEY", str(default))
    monkeypatch.setenv("SOPS_AGE_KEY", str(default))
    monkeypatch.setenv("AGE_RECIPIENT", str(default.to_public()))
    monkeypatch.setenv("SOPS_AGE_RECIPIENT", str(default.to_public()))
    return staging, default


def test_staging_resolver_uses_staging_key_and_ignores_global_age_overrides(monkeypatch, keys):
    from sandbox.staging_env import resolve_staging_age_key

    staging, _default = keys
    private, recipient = resolve_staging_age_key()
    assert private == str(staging)
    assert recipient == str(staging.to_public())


def test_staging_write_passes_only_derived_staging_recipient(monkeypatch, github, keys):
    from sandbox import env_store_push

    staging, default = keys
    observed = []

    def encrypt(src, dest, recipient, filename_override=None):
        observed.append(recipient)
        observed.append(pyrage.encrypt(src.read_bytes(), [Recipient.from_str(recipient)]))
        dest.write_text("sops:\n  version: fake\nENC[AES256_GCM,data:fake]\n")

    monkeypatch.setattr(env_store_push, "run_sops_encrypt", encrypt)
    write_staging_env(CentralConfigStore(OWNER, "token"), REPO, {"VALUE": "private-value"}, expected_sha=None)
    assert observed[0] == str(staging.to_public())
    assert observed[0] != str(default.to_public())
    assert pyrage.decrypt(observed[1], [staging]) == b"VALUE=private-value\n"
    with pytest.raises(Exception):
        pyrage.decrypt(observed[1], [default])


def test_staging_read_passes_only_staging_private_key_to_decryptor(monkeypatch, github, keys):
    staging, default = keys
    github.seed(f"env/{REPO}/staging.env", "VALUE=1\n")
    observed = []

    def decrypt(_ciphertext, *, age_private_key, target_filename):
        observed.append((age_private_key, target_filename))
        return "VALUE=1\n"

    monkeypatch.setattr("sandbox.env_store.decrypt_sops_payload", decrypt)
    assert read_staging_env(CentralConfigStore(OWNER, "token"), REPO).values == {"VALUE": "1"}
    assert observed == [(str(staging), "staging.env")]
    assert observed[0][0] != str(default)


def test_missing_staging_key_fails_closed_even_when_global_keys_exist(monkeypatch, github):
    monkeypatch.delenv("STAGING_AGE_PRIVATE_KEY", raising=False)
    monkeypatch.setenv("AGE_PRIVATE_KEY", str(identity()))
    monkeypatch.setenv("SOPS_AGE_KEY", str(identity()))
    monkeypatch.setenv("AGE_RECIPIENT", "age1globalrecipient")
    monkeypatch.setenv("SOPS_AGE_RECIPIENT", "age1sopsrecipient")
    with pytest.raises(StagingEnvError, match="staging_age_private_key.*STAGING_AGE_PRIVATE_KEY"):
        write_staging_env(CentralConfigStore(OWNER, "token"), REPO, {"VALUE": "x"}, expected_sha=None)


def test_existing_staging_file_without_key_fails_closed(monkeypatch, github):
    github.seed(f"env/{REPO}/staging.env", "VALUE=x\n")
    monkeypatch.delenv("STAGING_AGE_PRIVATE_KEY", raising=False)
    monkeypatch.setenv("AGE_PRIVATE_KEY", str(identity()))
    with pytest.raises(StagingEnvError, match="STAGING_AGE_PRIVATE_KEY"):
        read_staging_env(CentralConfigStore(OWNER, "token"), REPO)


def test_unmigrated_staging_ciphertext_has_actionable_error(monkeypatch, github, keys):
    github.seed(f"env/{REPO}/staging.env", "VALUE=x\n")
    monkeypatch.setattr("sandbox.env_store.decrypt_sops_payload", lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError()))
    with pytest.raises(StagingEnvError, match="staging.env.*has not been migrated yet.*staging key migration on the Factory Host"):
        read_staging_env(CentralConfigStore(OWNER, "token"), REPO)
