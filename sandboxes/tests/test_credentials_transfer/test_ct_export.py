"""What an export carries, and that nothing in the file or in a failure is readable without the passphrase."""

import json

import pytest

from ct_support import (AGE_AVAILABLE, AGY_CLIENT_SECRET, EVERY_SECRET, GITHUB, MODAL_ID, MODAL_SECRET, OPENCODE, PASSPHRASE, REFRESH,
                        TEST_TOKEN, FAST_CRYPTO, REAL_CRYPTO, age_decrypt)
from sandbox import age_passphrase as age
from sandbox.credentials_transfer import EXCLUDED_SECRET_KEYS, NothingToTransfer, carried_keys


def contents(file: bytes) -> dict:
    return json.loads(FAST_CRYPTO.decrypt(file, PASSPHRASE))


def test_the_file_holds_no_plaintext_credential(source):
    file = source.transfer(REAL_CRYPTO).export_file(PASSPHRASE)
    assert file.startswith(b"-----BEGIN AGE ENCRYPTED FILE-----")
    for secret in EVERY_SECRET:
        assert secret.encode() not in file
    # Not even through the armor's base64.
    import base64
    raw = base64.b64decode(b"".join(file.strip().splitlines()[1:-1]))
    for secret in EVERY_SECRET:
        assert secret.encode() not in raw


def test_it_carries_connections_and_the_host_held_sign_ins_and_nothing_else(source):
    items = contents(source.transfer().export_file(PASSPHRASE))["items"]
    by_type = {}
    for item in items:
        by_type.setdefault(item["type"], []).append(item)
    assert {p["name"]: (p["token_id"], p["token_secret"], p["default"]) for p in by_type["modal_profile"]} == {
        "work": (MODAL_ID, MODAL_SECRET, False), "side": ("ak-test-id-0000000000z9", "as-test-secret-0000000y8x7", True)}
    assert {c["key"]: c["value"] for c in by_type["connection"]} == {"gh_token": GITHUB, "test_token": TEST_TOKEN}
    assert by_type["opencode_sign_in"] == [{"type": "opencode_sign_in", "key": OPENCODE}]
    [agy] = by_type["antigravity_sign_in"]
    assert (agy["refresh_token"], agy["client_secret"], agy["subject"]) == (REFRESH, AGY_CLIENT_SECRET, "google-sub")
    assert "short-lived" not in json.dumps(items)  # an access token is not carried: it expires within the hour
    # No setting, and no Codex or Claude Sign-in, appears under any name.
    assert {item["type"] for item in items} == {"modal_profile", "connection", "antigravity_sign_in", "opencode_sign_in"}


def test_a_sign_in_that_needs_signing_in_again_has_nothing_to_move(source):
    from sandbox.antigravity import _state

    _state.modify(source.store, lambda state: setattr(state.accounts[0], "sign_in_required", True))
    types = [item["type"] for item in contents(source.transfer().export_file(PASSPHRASE))["items"]]
    assert "antigravity_sign_in" not in types


def test_every_secret_key_is_carried_or_excluded(source, keys):
    """Structural: a secret registry key added by a later slice must travel, or be excluded in code with a reason."""
    for index, key in enumerate(keys.credentials()):
        if key.name not in EXCLUDED_SECRET_KEYS:
            from sandbox.host_config import _state
            def store(record):
                record.seeded.append(key.name)
                record.entries[key.name] = _state.Entry(value=f"stored-value-{index:04d}-0123456789")
            _state.modify(source.store, _state.CREDENTIALS_RECORD, store)
    carried = {item["key"]: item["value"] for item in contents(source.transfer().export_file(PASSPHRASE))["items"] if item["type"] == "connection"}
    missing = [key.name for key in keys.credentials() if key.name not in carried and key.name not in EXCLUDED_SECRET_KEYS]
    assert not missing, f"secret registry keys neither carried nor excluded: {missing}"
    assert {key.name for key in carried_keys(source.config)} | set(EXCLUDED_SECRET_KEYS) == {key.name for key in keys.credentials()}
    assert all(reason.strip() for reason in EXCLUDED_SECRET_KEYS.values()), "an exclusion must state its reason"
    assert set(EXCLUDED_SECRET_KEYS) <= {key.name for key in keys.credentials()}, "an exclusion names a key that does not exist"


def test_a_secret_key_added_to_the_registry_travels_with_no_change_here(tmp_path, monkeypatch):
    from sandbox.host_config import Key
    from ct_support import Host, registry

    later = registry(Key("cloudflare_tunnel_token", "Cloudflare tunnel token", secret=True))
    monkeypatch.setattr("sandbox.host_config._service.REGISTRY", later)
    source, target = Host(tmp_path / "a", later), Host(tmp_path / "b", later)
    source.config.save("cloudflare_tunnel_token", "tunnel-0123456789abcdef")
    file = source.transfer().export_file(PASSPHRASE)
    assert [r["outcome"] for r in target.transfer().import_file(file, PASSPHRASE)["items"]] == ["added"]
    assert target.config.resolve("cloudflare_tunnel_token") == "tunnel-0123456789abcdef"


def test_a_short_passphrase_is_refused_before_anything_is_read(source, monkeypatch):
    def boom(*args, **kwargs):
        raise AssertionError("credentials were read")

    monkeypatch.setattr("sandbox.credentials_transfer._service._collect.collect", boom)
    with pytest.raises(age.InvalidPassphrase):
        source.transfer().export_file("too short")


def test_an_empty_factory_has_nothing_to_transfer(target):
    with pytest.raises(NothingToTransfer):
        target.transfer().export_file(PASSPHRASE)


@pytest.mark.skipif(not AGE_AVAILABLE, reason="the age command is not installed")
def test_the_file_opens_with_the_age_command(source, tmp_path):
    path = tmp_path / "transfer.age"
    path.write_bytes(source.transfer(REAL_CRYPTO).export_file(PASSPHRASE))
    assert age_decrypt(path, PASSPHRASE, tmp_path / "plain.json") == 0
    document = json.loads((tmp_path / "plain.json").read_text())
    assert document["kind"] == "software-factory-credentials-transfer" and document["schema_version"] == 1


def test_generated_status_secrets_stay_on_their_host(source, target):
    names = ("codex_status_secret", "claude_status_secret")
    before = {name: target.config.resolve(name) for name in names}
    source_values = {name: source.config.resolve(name) for name in names}
    file = source.transfer().export_file(PASSPHRASE)
    document = contents(file)
    assert not ({item.get("key") for item in document["items"]} & set(names))
    target.transfer().import_file(file, PASSPHRASE)
    assert {name: target.config.resolve(name) for name in names} == before
    assert all(source_values[name] != before[name] for name in names)
