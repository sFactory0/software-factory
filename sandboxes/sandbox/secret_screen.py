"""Reject credential-like fields and secret values in text that leaves the factory."""

from __future__ import annotations

import re
from typing import Any

_SECRET_KEY_PARTS = (
    "password", "passwd", "secret", "token", "private_key", "access_key", "secret_key",
    "api_key", "database_url", "connection_string", "age_key", "credential",
)
_SECRET_VALUE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"AGE-SECRET-KEY-[A-Z0-9]{20,}"),
    re.compile(r"ENC\[AES\d+_GCM,"),
    re.compile(r"\bsops:\s*\n", re.MULTILINE),
    re.compile(r"://[^/\s:@]+:[^/\s@]+@"),
    re.compile(r"\b(?:ghp|gho|ghs|github_pat)_[A-Za-z0-9_]{12,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----"),
)


class SecretScreenError(ValueError):
    """Raised when text or a mapping holds credential-like keys or a secret value."""


def _check_text_for_secrets(text: str, *, where: str, known_secrets: tuple[str, ...]) -> None:
    for pattern in _SECRET_VALUE_PATTERNS:
        if pattern.search(text):
            raise SecretScreenError(f"{where} cannot contain a credential or secret value.")
    for secret in known_secrets:
        if secret and len(secret) >= 6 and secret in text:
            raise SecretScreenError(f"{where} cannot contain a credential or secret value.")


def assert_no_secrets(
    value: Any, *, where: str = "text", known_secrets: tuple[str, ...] = ()
) -> None:
    """Reject credential-like keys or secret value patterns in a string or nested mapping."""
    if isinstance(value, str):
        _check_text_for_secrets(value, where=where, known_secrets=known_secrets)
        return
    if isinstance(value, (list, tuple)):
        for idx, item in enumerate(value):
            assert_no_secrets(item, where=f"{where}[{idx}]", known_secrets=known_secrets)
        return
    if isinstance(value, dict):
        for key, child in value.items():
            key_text = str(key).lower()
            if any(part in key_text for part in _SECRET_KEY_PARTS) and child not in (None, "", [], {}):
                raise SecretScreenError(f"{where}.{key} cannot hold credential values.")
            assert_no_secrets(child, where=f"{where}.{key}", known_secrets=known_secrets)


__all__ = ["SecretScreenError", "assert_no_secrets"]
