"""Fenced save-back: stale tokens are refused, blobs must match the Provider, and every save bumps the version."""

import dataclasses
import json
import sqlite3

import pytest

from sandbox.sign_ins import LeaseLost

from sign_in_support import SYNTHETIC_FILES

pytestmark = pytest.mark.slow_sandbox


def _version_and_saved(signs, lease):
    with sqlite3.connect(signs.database.path) as db:
        version = db.execute("SELECT version FROM sign_ins WHERE id=?", (lease.sign_in_id,)).fetchone()[0]
        saved = db.execute("SELECT saved_version FROM sign_in_leases WHERE token=?", (lease.token,)).fetchone()
    return version, (saved[0] if saved else None)


def _codex_lease(signs, label="sandbox-1"):
    return signs.lease("codex", consumer_kind="modal_sandbox", consumer_label=label, ttl_seconds=600)


def test_save_writes_blobs_bumps_version_records_saved_version_and_keeps_the_lease(signs, add_signed_in):
    _, sign_in_id = add_signed_in("codex")
    lease = _codex_lease(signs)
    before, _ = _version_and_saved(signs, lease)
    rotated = {"auth.json": b'{"tokens":{"access_token":"rotated","refresh_token":"rotated-r"}}'}
    lease.save(rotated)
    assert lease.files == rotated
    assert _version_and_saved(signs, lease) == (before + 1, before + 1)
    lease.save(rotated)
    assert _version_and_saved(signs, lease) == (before + 2, before + 2)
    assert signs.eligibility("codex")[0]["eligible"] is False  # the lease was kept through both saves
    lease.release()
    again = _codex_lease(signs, label="next")
    assert again.sign_in_id == sign_in_id
    assert again.files == rotated


@pytest.mark.parametrize("files, message", [
    ({}, "do not match provider"),
    ({"auth.json": b"{}", "extra.json": b"{}"}, "do not match provider"),
    ({"auth.json": "text, not bytes"}, "must be bytes"),
    ({"auth.json": b"\xff\xfe"}, "UTF-8 text"),
    ({"auth.json": b"x" * 100_001}, "larger than 100000 bytes"),
])
def test_save_refuses_blobs_that_do_not_match_the_provider(signs, add_signed_in, files, message):
    add_signed_in("codex")
    lease = _codex_lease(signs)
    before, _ = _version_and_saved(signs, lease)
    with pytest.raises(ValueError, match=message):
        lease.save(files)
    assert _version_and_saved(signs, lease)[0] == before
    assert lease.files == {"auth.json": SYNTHETIC_FILES["codex"]["auth.json"]}


def test_a_blob_of_exactly_the_limit_is_accepted(signs, add_signed_in):
    add_signed_in("codex")
    lease = _codex_lease(signs)
    lease.save({"auth.json": b"x" * 100_000})
    assert len(lease.files["auth.json"]) == 100_000


def test_claude_save_drops_runtime_caches_from_the_saved_copy(signs, add_signed_in):
    add_signed_in("claude")
    lease = signs.lease("claude", consumer_kind="modal_sandbox", consumer_label="sandbox-1", ttl_seconds=600)
    config = {"oauthAccount": {"emailAddress": "user@example.test"},
              "cachedFeatureFlags": "x" * 90_000, "cachedGrowthBookFeatures": "y" * 90_000}
    files = {".credentials.json": SYNTHETIC_FILES["claude"][".credentials.json"],
             ".claude.json": json.dumps(config).encode()}
    assert len(files[".claude.json"]) > 100_000
    lease.save(files)
    assert json.loads(lease.files[".claude.json"]) == {"oauthAccount": {"emailAddress": "user@example.test"}}
    lease.release()


def test_claude_save_still_refuses_an_oversized_config_without_runtime_caches(signs, add_signed_in):
    add_signed_in("claude")
    lease = signs.lease("claude", consumer_kind="modal_sandbox", consumer_label="sandbox-1", ttl_seconds=600)
    before, _ = _version_and_saved(signs, lease)
    config = {"oauthAccount": {"emailAddress": "user@example.test"}, "large": "x" * 100_001}
    files = {".credentials.json": SYNTHETIC_FILES["claude"][".credentials.json"],
             ".claude.json": json.dumps(config).encode()}
    with pytest.raises(ValueError, match="larger than 100000 bytes"):
        lease.save(files)
    assert _version_and_saved(signs, lease)[0] == before
    assert lease.files == SYNTHETIC_FILES["claude"]


def test_claude_save_keeps_a_config_that_is_not_a_json_object(signs, add_signed_in):
    add_signed_in("claude")
    lease = signs.lease("claude", consumer_kind="modal_sandbox", consumer_label="sandbox-1", ttl_seconds=600)
    files = {".credentials.json": SYNTHETIC_FILES["claude"][".credentials.json"], ".claude.json": b"not json"}
    lease.save(files)
    assert lease.files == files
    lease.release()


def test_a_stale_token_cannot_save_or_release(signs, add_signed_in):
    add_signed_in("codex")
    lease = _codex_lease(signs)
    forged = dataclasses.replace(lease, token="0" * 32)
    with pytest.raises(LeaseLost):
        forged.save(SYNTHETIC_FILES["codex"])
    with pytest.raises(LeaseLost):
        forged.release()
    lease.release()
    with pytest.raises(LeaseLost):
        lease.save(SYNTHETIC_FILES["codex"])


def test_release_is_idempotent_for_the_same_lease_object(signs, add_signed_in):
    add_signed_in("codex")
    lease = _codex_lease(signs)
    lease.release()
    lease.release()
    assert lease.files == {}
    assert signs.eligibility("codex")[0]["eligible"] is True


def test_a_copied_token_is_refused_once_its_lease_has_been_released(signs, add_signed_in):
    add_signed_in("codex")
    owner = _codex_lease(signs)
    copy_of_token = dataclasses.replace(owner)
    owner.release()
    successor = _codex_lease(signs, label="successor")
    with pytest.raises(LeaseLost):
        copy_of_token.save(SYNTHETIC_FILES["codex"])
    assert successor.token != owner.token
    assert signs.eligibility("codex")[0]["eligible"] is False


def test_reattach_returns_a_live_lease_without_blobs_and_refuses_a_dead_token(signs, add_signed_in):
    _, sign_in_id = add_signed_in("codex")
    lease = signs.lease("codex", consumer_kind="openshell_sandbox", consumer_label="Sandbox one",
                        selection=sign_in_id, ttl_seconds=600, external_ref="box-1")
    again = signs.reattach(lease.token)
    assert (again.token, again.sign_in_id, again.account_id, again.provider, again.sharing,
            again.sign_in_name, again.account_name, again.identity, again.consumer_kind,
            again.consumer_label, again.external_ref) == (
        lease.token, lease.sign_in_id, lease.account_id, "codex", "exclusive",
        lease.sign_in_name, lease.account_name, lease.identity, "openshell_sandbox",
        "Sandbox one", "box-1")
    assert again.files == {}
    again.save(SYNTHETIC_FILES["codex"])
    again.release()
    with pytest.raises(LeaseLost):
        signs.reattach(lease.token)
    with pytest.raises(ValueError, match="token"):
        signs.reattach("")


def test_reattach_finds_a_held_lease_and_its_release_remains_refused(signs, add_signed_in):
    _, sign_in_id = add_signed_in("codex")
    lease = _codex_lease(signs)
    lease.hold("unconfirmed")
    reattached = signs.reattach(lease.token)
    assert reattached.consumer_label == "sandbox-1"
    with pytest.raises(RuntimeError, match="recovering"):
        reattached.release()
