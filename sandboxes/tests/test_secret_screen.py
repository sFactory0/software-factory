"""Secret screening rejects credential-like keys, patterns, and known secret values."""

from __future__ import annotations

import pytest

from sandbox.secret_screen import SecretScreenError, assert_no_secrets


def test_secret_exclusion_rejects_secret_keys_patterns_and_known_secrets() -> None:
    with pytest.raises(SecretScreenError, match="cannot hold credential values"):
        assert_no_secrets({"api_key": "harmless-label"})
    with pytest.raises(SecretScreenError, match="cannot contain a credential or secret value"):
        assert_no_secrets({"exact_text": "AGE-SECRET-KEY-1234567890ABCDEFGHIJKLMNOPQRST"})
    with pytest.raises(SecretScreenError, match="cannot contain a credential or secret value"):
        assert_no_secrets({"exact_text": "postgres://user:supersecret@db.internal:5432/app"})
    with pytest.raises(SecretScreenError, match="cannot contain a credential or secret value"):
        assert_no_secrets(
            {"exact_text": "token=runtime-top-secret"},
            known_secrets=("runtime-top-secret",),
        )
    assert_no_secrets({"note": "A harmless description with no credential."})
