"""Gathering what a Credentials Transfer carries from this Factory's stores."""

from sandbox.antigravity import _transfer as antigravity
from sandbox.host_config import HostConfig, ModalProfiles
from sandbox.opencode import stored_key
from sandbox.sign_ins import SignIns

from . import _connections


def collect(config: HostConfig, modal: ModalProfiles, signs: SignIns) -> list[dict]:
    """Every Modal Profile, carried secret key, ready Antigravity Sign-in, and the OpenCode key, as plain dicts."""
    items: list[dict] = []
    for entry in modal.entries():
        items.append({
            "type": "modal_profile", "name": entry.name, "token_id": entry.token_id, "token_secret": entry.token_secret,
            "environment": entry.environment, "default": entry.default,
        })
    for name, value in _connections.stored_secrets(config).items():
        items.append({"type": "connection", "key": name, "value": value})
    for row in antigravity.carried(signs):
        items.append({"type": "antigravity_sign_in", **row})
    key = stored_key(signs)
    if key:
        items.append({"type": "opencode_sign_in", "key": key})
    return items
