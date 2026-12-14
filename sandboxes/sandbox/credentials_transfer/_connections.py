"""The Host Configuration's secret keys, enumerated from the registry so keys added by later slices travel with no change here."""

from sandbox.host_config import HostConfig, Key
from sandbox.host_config import _state

# Secret registry keys a transfer leaves out, each with the reason. A secret key that is neither carried nor listed here
# fails ``test_every_secret_key_is_carried_or_excluded``, so a new credential can never be left out by accident.
#
# Status secrets authenticate callbacks to one Factory Backend, rather than a service Connection. Keep the target's
# generated secrets so importing Connections never breaks its existing sandboxes. Source callbacks still target the source.
EXCLUDED_SECRET_KEYS: dict[str, str] = {
    "codex_status_secret": "Generated for this Factory Backend; importing it would invalidate its running sandboxes.",
    "claude_status_secret": "Generated for this Factory Backend; importing it would invalidate its running sandboxes.",
    "t3_usage_secret": "Generated for this Factory Backend; importing it would invalidate its running sandboxes.",
    "factory_host_connection": "Host-specific: verify the target Factory Host connection in Settings → Connections on this Factory.",
    "docker_connection": "Host-specific: the browser-approved OAuth session must be reconnected in Settings → Connections on the target Factory.",
}


def carried_keys(config: HostConfig) -> tuple[Key, ...]:
    """Every secret key of the registry except the excluded ones."""
    return tuple(key for key in config.registry.credentials() if key.name not in EXCLUDED_SECRET_KEYS)


def stored_secrets(config: HostConfig) -> dict[str, str]:
    """Carried keys that hold a stored value. A key that was never saved, imported, or generated is simply absent."""
    stored: dict[str, str] = {}
    for key in carried_keys(config):
        entry = _state.read(config.store, key, config._environ)
        if entry is not None and entry.value:
            stored[key.name] = entry.value
    return stored
