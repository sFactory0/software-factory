"""The credential policy for the Factory Database browser (ADR 0229, ADR 0130).

The browser shows the Factory Host's own ``factory.db`` to a Dashboard login, so every value passes through this module
before it leaves the Factory Backend. A value is masked when its name says it is a credential, when its text has the
shape of a token or key, or when it belongs to a credential record, whose every leaf is masked. Masking keeps names and
structure, so an operator still sees which credentials exist, never a value.
"""

from __future__ import annotations

import re
from typing import Any

MASK = "[masked]"

# Records whose every leaf is a credential or a login-flow secret. Their structure stays visible; their values do not.
SECRET_RECORDS = frozenset(
    {
        "host_credentials",  # every secret Host Configuration key (ADR 0130 decision 5)
        "opencode_sign_in",  # legacy OpenCode sign-in tokens
        "antigravity_accounts",  # legacy Antigravity account tokens
        "context7_login",  # Context7 login state
        "device_signins",  # device sign-in state with approval codes and sessions
        "t3_connect",  # T3 Connect device and token state
        "tailscale_connection",  # Tailscale credentials
        "trusted_devices",  # trusted-device enrolment state
    }
)

# Column names that are not credential-shaped but hold a login handle or a flow state (ADR 0130).
_MASKED_COLUMNS = frozenset({("sign_ins", "login"), ("github_app_flows", "state")})

_CAMEL_BOUNDARY = re.compile(r"([a-z0-9])([A-Z])")
_CREDENTIAL_NAME = re.compile(
    r"secret|passw|passphrase|credential|cookie|bearer|digest|verifier|authorization|encrypted$"
    r"|(?:^|[_\-])(?:access|signing|private|api|secret|encryption|age)[_\-]?key"
    r"|token[_\-]?hash"
    r"|(?:^|[_\-])(?:token|session|approval[_\-]?code|device[_\-]?code|auth[_\-]?code)(?:[_\-]?id)?$"
    r"|oauth[_\-]?state"
)

# Values with the shape of a credential, wherever they appear. A match is replaced; the text around it stays readable.
_SECRET_SHAPES = tuple(
    re.compile(pattern, re.DOTALL)
    for pattern in (
        r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?-----END [A-Z0-9 ]*PRIVATE KEY-----",
        r"(?<![A-Za-z0-9])github_pat_[A-Za-z0-9_]{20,}",
        r"(?<![A-Za-z0-9])gh[pousr]_[A-Za-z0-9]{20,}",
        r"(?<![A-Za-z0-9])sk-(?:ant-|proj-)?[A-Za-z0-9_\-]{20,}",
        r"(?<![A-Za-z0-9])xox[abprs]-[A-Za-z0-9-]{10,}",
        r"(?<![A-Za-z0-9])AKIA[0-9A-Z]{16}",
        r"(?<![A-Za-z0-9])ya29\.[A-Za-z0-9_\-]{20,}",
        r"AGE-SECRET-KEY-1[0-9A-Z]{20,}",
        r"(?<![A-Za-z0-9])eyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}",
        r"(?<![A-Za-z0-9])(?:ak|as)-[A-Za-z0-9]{20,}",
        r"(?i)\bbearer\s+[A-Za-z0-9._~+/\-]{12,}=*",
    )
)


def is_credential_name(name: str) -> bool:
    """Whether a key, column or field name says it holds a credential. Hints are exempt: ADR 0130 shows them."""
    snake = _CAMEL_BOUNDARY.sub(r"\1_\2", name).lower()
    return "hint" not in snake and _CREDENTIAL_NAME.search(snake) is not None


def is_masked_column(table: str, column: str) -> bool:
    return (table, column) in _MASKED_COLUMNS or is_credential_name(column)


def mask_text(text: str) -> str:
    """Replace each credential-shaped substring of ``text``."""
    masked = text
    for shape in _SECRET_SHAPES:
        masked = shape.sub(MASK, masked)
    return masked


def mask_json(value: Any) -> Any:
    """A copy of a parsed JSON value with credential-named entries and credential-shaped strings masked."""
    if isinstance(value, dict):
        return {
            key: (MASK if item is not None and is_credential_name(str(key)) else mask_json(item))
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [mask_json(item) for item in value]
    if isinstance(value, str):
        return mask_text(value)
    return value


def _mask_leaves(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _mask_leaves(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_mask_leaves(item) for item in value]
    return None if value is None else MASK


def mask_singleton(record_name: str | None, value: Any) -> Any:
    """A singleton record's parsed JSON, with every leaf masked when the record is a credential record."""
    if record_name in SECRET_RECORDS:
        return _mask_leaves(value)
    return mask_json(value)


__all__ = [
    "MASK",
    "SECRET_RECORDS",
    "is_credential_name",
    "is_masked_column",
    "mask_json",
    "mask_singleton",
    "mask_text",
]
