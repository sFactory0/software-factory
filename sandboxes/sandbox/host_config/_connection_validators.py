"""Shape checks for the Connections whose service offers no cheap read-only check (ADR 0130, decision 3).

Every function is local: it never makes a network call, returns the normalized value or raises ``Rejected`` with fixed
text, and never puts the submitted value in a message. A value that passes is well formed, not proven to work.
"""

import base64
import binascii
import json

from ._errors import Rejected
from ._validators import _single_line

_AGE_PREFIX = "AGE-SECRET-KEY-1"
_BECH32_ALPHABET = "qpzry9x8gf2tvdw0s3jn54khce6mua7l"
_AGE_HRP = "age-secret-key-"
_AGE_KEY_LENGTH = len(_AGE_PREFIX) + 58


def _bech32_polymod(values: list[int]) -> int:
    generator = (0x3B6A57B2, 0x26508E6D, 0x1EA119FA, 0x3D4233DD, 0x2A1462B3)
    check = 1
    for value in values:
        top = check >> 25
        check = (check & 0x1FFFFFF) << 5 ^ value
        for bit in range(5):
            if (top >> bit) & 1:
                check ^= generator[bit]
    return check


def _bech32_valid(text: str, hrp: str) -> bool:
    """BIP-173 checksum of ``text`` (the data part and checksum, lowercase) under ``hrp``."""
    try:
        data = [_BECH32_ALPHABET.index(char) for char in text]
    except ValueError:
        return False
    expanded = [ord(char) >> 5 for char in hrp] + [0] + [ord(char) & 31 for char in hrp]
    return _bech32_polymod(expanded + data) == 1


def age_private_key(value: str) -> str:
    """One ``AGE-SECRET-KEY-1…`` identity: right prefix, length, alphabet, and bech32 checksum (catches typos)."""
    message = "Enter one age secret key: a line that starts with AGE-SECRET-KEY-1."
    value = _single_line(value, "an age secret key", 256)
    if not value.startswith(_AGE_PREFIX) or len(value) != _AGE_KEY_LENGTH or value != value.upper():
        raise Rejected(message)
    # age writes the key in uppercase; the checksum is defined over the lowercase form.
    if not _bech32_valid(value[len(_AGE_PREFIX):].lower(), _AGE_HRP):
        raise Rejected("This age secret key has a typo: its checksum does not match. Paste it again from the key file.")
    return value


def age_public_key(value: str) -> str:
    """The public recipient of one age secret key, for display only. Never returns the private value."""
    from pyrage.x25519 import Identity

    return str(Identity.from_str(value).to_public())


def tunnel_token(value: str) -> str:
    """A Cloudflare Tunnel token: base64 of a JSON object with the account (``a``), tunnel (``t``), and secret (``s``)."""
    message = "Enter the tunnel token from Cloudflare (the long string after --token in the tunnel's install command)."
    value = _single_line(value, "a tunnel token", 2048)
    if any(char.isspace() for char in value):
        raise Rejected(message)
    try:
        decoded = json.loads(base64.b64decode(value + "=" * (-len(value) % 4), validate=True))
    except (binascii.Error, ValueError, UnicodeDecodeError):
        raise Rejected(message) from None
    if not isinstance(decoded, dict) or not all(isinstance(decoded.get(field), str) and decoded[field] for field in ("a", "t", "s")):
        raise Rejected(message)
    return value


def admin_token(value: str) -> str:
    """The Resource Plane Admin Token: one string with no whitespace; the Resource Plane itself decides if it is right."""
    value = _single_line(value, "an admin token", 512)
    if any(char.isspace() for char in value):
        raise Rejected("An admin token has no spaces. Paste only the token.")
    return value
