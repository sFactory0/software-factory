"""Age recipient configuration and private-key derivation tests."""

import pytest
from pyrage.x25519 import Identity

from sandbox.env_store_push import resolve_age_recipient


def test_resolves_explicit_recipient_before_environment(monkeypatch):
    monkeypatch.setenv("AGE_RECIPIENT", " age1fromenv ")
    assert resolve_age_recipient(" age1explicit ") == "age1explicit"


def test_resolves_age_recipient_environment(monkeypatch):
    monkeypatch.setenv("AGE_RECIPIENT", " age1configured ")
    monkeypatch.setenv("SOPS_AGE_RECIPIENT", "age1sops")
    assert resolve_age_recipient() == "age1configured"


def test_resolves_sops_age_recipient_fallback(monkeypatch):
    monkeypatch.delenv("AGE_RECIPIENT", raising=False)
    monkeypatch.setenv("SOPS_AGE_RECIPIENT", " age1sops ")
    assert resolve_age_recipient() == "age1sops"


def test_derives_recipient_from_age_private_key_environment(monkeypatch):
    identity = Identity.generate()
    monkeypatch.delenv("AGE_RECIPIENT", raising=False)
    monkeypatch.delenv("SOPS_AGE_RECIPIENT", raising=False)
    monkeypatch.setenv("AGE_PRIVATE_KEY", str(identity))
    assert resolve_age_recipient() == str(identity.to_public())


def test_derives_recipient_from_explicit_age_key(monkeypatch):
    identity = Identity.generate()
    monkeypatch.delenv("AGE_RECIPIENT", raising=False)
    monkeypatch.delenv("SOPS_AGE_RECIPIENT", raising=False)
    monkeypatch.delenv("AGE_PRIVATE_KEY", raising=False)
    monkeypatch.delenv("SOPS_AGE_KEY", raising=False)
    assert resolve_age_recipient(age_key=str(identity)) == str(identity.to_public())


def test_missing_recipient_configuration_fails_loudly(monkeypatch):
    monkeypatch.delenv("AGE_RECIPIENT", raising=False)
    monkeypatch.delenv("SOPS_AGE_RECIPIENT", raising=False)
    monkeypatch.delenv("AGE_PRIVATE_KEY", raising=False)
    monkeypatch.delenv("SOPS_AGE_KEY", raising=False)
    with pytest.raises(ValueError, match="Age recipient not configured"):
        resolve_age_recipient()


def test_configured_recipient_wins_over_a_private_key_in_the_environment(monkeypatch):
    configured, private = Identity.generate(), Identity.generate()
    monkeypatch.setenv("AGE_RECIPIENT", str(configured.to_public()))
    monkeypatch.setenv("AGE_PRIVATE_KEY", str(private))
    assert resolve_age_recipient() == str(configured.to_public())


def test_malformed_private_key_error_does_not_include_secret(monkeypatch):
    secret = "not-a-valid-age-private-key"
    monkeypatch.delenv("AGE_RECIPIENT", raising=False)
    monkeypatch.delenv("SOPS_AGE_RECIPIENT", raising=False)
    with pytest.raises(ValueError) as error:
        resolve_age_recipient(age_key=secret)
    assert secret not in str(error.value)
