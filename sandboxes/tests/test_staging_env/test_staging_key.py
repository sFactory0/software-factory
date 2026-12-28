"""The staging file has its own key, independent of global Age settings."""

from __future__ import annotations

import os
import subprocess

import pytest
import pyrage
from pyrage.x25519 import Identity, Recipient

from sandbox.config_store import CentralConfigStore
from sandbox.staging_env import StagingEnvError, read_env_file_text, read_staging_env, write_staging_env

from .conftest import OWNER, REPO

pytestmark = pytest.mark.slow_sandbox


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


def test_wrong_staging_key_reports_recipient_and_current_key_without_secrets(monkeypatch, github, keys):
    staging, _default = keys
    other = identity()
    recipient = str(other.to_public())
    github.seed(f"env/{REPO}/staging.env", f"sops_age__list_0__map_recipient={recipient}\n", encrypted=False)
    monkeypatch.setattr("sandbox.env_store.decrypt_sops_payload", lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError("private")))
    with pytest.raises(StagingEnvError) as raised:
        read_staging_env(CentralConfigStore(OWNER, "token"), REPO)
    message = str(raised.value)
    assert "differ" in message and recipient[:12] + "..." in message
    assert str(staging.to_public())[:12] + "..." in message
    assert str(staging) not in message and str(other) not in message and "private" not in message


def test_matching_recipient_reports_unreadable_file_and_exception_type(monkeypatch, github, keys):
    staging, _default = keys
    github.seed(f"env/{REPO}/staging.env", f"sops_age__list_0__map_recipient={staging.to_public()}\n", encrypted=False)
    monkeypatch.setattr("sandbox.env_store.decrypt_sops_payload", lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError("private")))
    with pytest.raises(StagingEnvError) as raised:
        read_staging_env(CentralConfigStore(OWNER, "token"), REPO)
    assert "could not be read with this Staging Key" in str(raised.value)
    assert "RuntimeError" in str(raised.value) and "private" not in str(raised.value)


def test_unparseable_recipient_metadata_falls_back_to_generic_error(monkeypatch, github, keys):
    github.seed(f"env/{REPO}/staging.env", "sops_age__list_0__map_recipient=not-an-age-recipient\n", encrypted=False)
    monkeypatch.setattr("sandbox.env_store.decrypt_sops_payload", lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError()))
    with pytest.raises(StagingEnvError) as raised:
        read_staging_env(CentralConfigStore(OWNER, "token"), REPO)
    assert "could not be decrypted (RuntimeError)" in str(raised.value)


def test_all_sops_recipient_lines_are_considered(monkeypatch, github, keys):
    staging, _default = keys
    first, second = identity(), staging
    ciphertext = (
        f"sops_age__list_0__map_recipient={first.to_public()}\n"
        f"sops_age__list_1__map_recipient={second.to_public()}\n"
    )
    github.seed(f"env/{REPO}/staging.env", ciphertext, encrypted=False)
    monkeypatch.setattr("sandbox.env_store.decrypt_sops_payload", lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError()))
    with pytest.raises(StagingEnvError) as raised:
        read_staging_env(CentralConfigStore(OWNER, "token"), REPO)
    assert "could not be read with this Staging Key" in str(raised.value)
    assert "differ" not in str(raised.value)


def test_named_staging_file_read_reports_different_key(monkeypatch, github, keys):
    staging, _default = keys
    other = identity().to_public()
    github.seed(
        f"env/{REPO}/staging.env", f"sops_age__list_0__map_recipient={other}\n", encrypted=False,
    )
    monkeypatch.setattr("sandbox.env_store.decrypt_sops_payload", lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError()))
    with pytest.raises(StagingEnvError) as raised:
        read_env_file_text(OWNER, "token", REPO, "staging.env", store=CentralConfigStore(OWNER, "token"))
    message = str(raised.value)
    assert "differ" in message and str(other)[:12] + "..." in message
    assert str(staging.to_public())[:12] + "..." in message and str(staging) not in message


def test_real_sops_dotenv_metadata_can_be_read_without_decryption(tmp_path, monkeypatch, github, keys):
    import shutil

    if not shutil.which("sops") or not shutil.which("age-keygen"):
        pytest.skip("sops and age-keygen are required for the real metadata contract")
    key_file = tmp_path / "age-key.txt"
    subprocess.run(["age-keygen", "-o", str(key_file)], capture_output=True, text=True, check=True)
    recipient = next(line.split(":", 1)[1].strip() for line in key_file.read_text().splitlines()
                     if line.startswith("# public key:"))
    plaintext = tmp_path / "staging.env"
    plaintext.write_text("VALUE=secret-value\n")
    ciphertext = subprocess.run(
        ["sops", "--encrypt", "--age", recipient, "--input-type", "dotenv", "--output-type", "dotenv",
         str(plaintext)], check=True, capture_output=True, text=True,
        env={**os.environ, "SOPS_AGE_KEY": ""},
    ).stdout
    github.seed(f"env/{REPO}/staging.env", ciphertext, encrypted=False)
    staging, _default = keys
    monkeypatch.setattr("sandbox.env_store.decrypt_sops_payload", lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError()))
    with pytest.raises(StagingEnvError) as raised:
        read_staging_env(CentralConfigStore(OWNER, "token"), REPO)
    assert "differ" in str(raised.value) and recipient[:12] + "..." in str(raised.value)
    assert str(staging) not in str(raised.value)
