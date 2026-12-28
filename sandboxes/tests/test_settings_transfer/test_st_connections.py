"""A Settings Export never contains the tunnel token, decryption key, or Resource Plane admin token (S4b, over S5)."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "test_host_config"))

from connection_support import ADMIN_TOKEN, AGE_KEY, EVERY_SECRET, OTHER_ADMIN_TOKEN, OTHER_AGE_KEY, TUNNEL_TOKEN  # noqa: E402
from sandbox.host_config import HostConfig, _state  # noqa: E402
import pytest

pytestmark = pytest.mark.slow_sandbox

SECRET_KEYS = ("tunnel_token", "age_private_key", "staging_age_private_key", "resource_plane_admin_token")


def fill(store):
    config = HostConfig(store)
    config.save("tunnel_token", TUNNEL_TOKEN)
    config.save("age_private_key", AGE_KEY)
    config.save("staging_age_private_key", OTHER_AGE_KEY)
    config.save("resource_plane_admin_token", ADMIN_TOKEN)
    config.save("resource_plane_domain", "rp.example.com")
    return config


def test_export_contains_none_of_the_new_secrets_but_does_carry_the_plain_domain_override(store, make_transfer):
    fill(store)
    # Even a secret that sits in the settings record by mistake is not exported: only the registry's exportable keys are read.
    _state.modify(store, _state.SETTINGS_RECORD, lambda record: record.entries.update(
        age_private_key=_state.Entry(value=OTHER_ADMIN_TOKEN)))
    exported = make_transfer(store).export()
    text = json.dumps(exported)
    assert not any(secret in text for secret in EVERY_SECRET)
    assert not any(name in text for name in SECRET_KEYS) and "host_credentials" not in text
    assert exported["sections"]["host_settings"] == {"resource_plane_domain": "rp.example.com"}


def test_an_import_cannot_write_the_new_secrets_even_when_the_file_names_them(target, make_transfer):
    from st_support import document

    names = {name: "whatever-value" for name in SECRET_KEYS}
    make_transfer(target).apply(document(host_settings={"git_name": "Ada", **names}), ["host_settings"])
    config = HostConfig(target)
    assert config.resolve("git_name") == "Ada"
    assert all(config.resolve(name) is None for name in SECRET_KEYS)
