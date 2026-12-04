"""Made-up values for tunnel and age keys plus Resource Plane access; none of them is real."""

import base64
import json

from sandbox.host_config import _connection_validators as shape

_BECH32 = shape._BECH32_ALPHABET


def age_key(fill: int = 5) -> str:
    """A well-formed ``AGE-SECRET-KEY-1…`` value: 52 data characters plus the bech32 checksum computed here."""
    data = [(fill + step) % 32 for step in range(52)]
    hrp = shape._AGE_HRP
    expanded = [ord(char) >> 5 for char in hrp] + [0] + [ord(char) & 31 for char in hrp]
    polymod = shape._bech32_polymod(expanded + data + [0] * 6) ^ 1
    checksum = [(polymod >> 5 * (5 - index)) & 31 for index in range(6)]
    return "AGE-SECRET-KEY-1" + "".join(_BECH32[value] for value in data + checksum).upper()


def tunnel_token(secret: str = "c2VjcmV0LXZhbHVl") -> str:
    document = {"a": "0123456789abcdef0123456789abcdef", "t": "11111111-2222-3333-4444-555555555555", "s": secret}
    return base64.b64encode(json.dumps(document).encode()).decode()


AGE_KEY = age_key(5)
OTHER_AGE_KEY = age_key(9)
TUNNEL_TOKEN = tunnel_token()
OTHER_TUNNEL_TOKEN = tunnel_token("b3RoZXItc2VjcmV0")
ADMIN_TOKEN = "rp-admin-0123456789abcdef0123"
OTHER_ADMIN_TOKEN = "rp-admin-fedcba98765432100000"
EVERY_SECRET = (AGE_KEY, OTHER_AGE_KEY, TUNNEL_TOKEN, OTHER_TUNNEL_TOKEN, ADMIN_TOKEN, OTHER_ADMIN_TOKEN)
