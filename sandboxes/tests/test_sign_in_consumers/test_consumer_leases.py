"""Consumers settle their Sign-in leases: save back, remove, then release, and hold whenever that is unconfirmed."""

from __future__ import annotations

import pytest

from sandbox.sign_in_consumers import hold_all, live_leases, release_all, save_back, settle_removed
from sandbox.sign_ins import Lease

pytestmark = pytest.mark.slow_sandbox

ROTATED = b'{"tokens":{"access_token":"rotated-access","refresh_token":"rotated-refresh"}}'
SANDBOX = "sandbox-1"


def _lease(signs, sign_in_id: str, *, ref: str = SANDBOX) -> Lease:
    return signs.lease(
        signs.sign_in(sign_in_id)["provider"],
        consumer_kind="openshell_sandbox",
        consumer_label="Sandbox one",
        selection=sign_in_id,
        ttl_seconds=3600,
        external_ref=ref,
    )


def _live_states(signs, ref: str = SANDBOX) -> dict[str, str]:
    """Sign-in id to lease state, for the consumer's live leases on one reference."""
    return {
        lease.sign_in_id: state
        for state, lease in live_leases(signs, consumer_kind="openshell_sandbox", external_ref=ref)
    }


def test_live_leases_reattach_by_the_external_reference_and_show_a_hold(signs, add_signed_in):
    sign_in_id = add_signed_in("codex")
    lease = _lease(signs, sign_in_id)

    rows = live_leases(signs, consumer_kind="openshell_sandbox", external_ref=SANDBOX)

    assert [(state, found.token, found.sign_in_id) for state, found in rows] == [("active", lease.token, sign_in_id)]
    assert rows[0][1].files == {}
    assert live_leases(signs, consumer_kind="openshell_sandbox", external_ref="sandbox-2") == []
    assert live_leases(signs, consumer_kind="docker_sandbox", external_ref=SANDBOX) == []

    hold_all([lease], "The sandbox could not be confirmed")

    assert _live_states(signs) == {sign_in_id: "held"}


def test_save_back_writes_exclusive_blobs_and_never_reads_a_shared_one(signs, add_signed_in):
    codex = add_signed_in("codex")
    opencode = add_signed_in("opencode", identity=None)
    leases = [(0, _lease(signs, codex)), (0, _lease(signs, opencode))]
    reads: list[tuple[str, str, int]] = []

    def read_blob(provider: str, filename: str, index: int) -> bytes:
        reads.append((provider, filename, index))
        return ROTATED

    outcome = save_back(leases, read_blob)

    assert outcome == {"saved": ["codex"], "held": []}
    assert reads == [("codex", "auth.json", 0)]
    release_all([lease for _, lease in leases])
    fresh = _lease(signs, codex, ref="sandbox-2")
    assert fresh.files == {"auth.json": ROTATED}
    release_all([fresh])


def test_each_account_is_read_from_its_own_home_and_saves_only_its_own_sign_in(signs, add_signed_in):
    primary = add_signed_in("codex", identity="first@example.test")
    second = add_signed_in("codex", identity="second@example.test", name="Second")
    leases = [(0, _lease(signs, primary)), (1, _lease(signs, second))]
    rotated = {0: b'{"tokens":{"refresh_token":"primary-new"}}', 1: b'{"tokens":{"refresh_token":"second-new"}}'}
    reads: list[int] = []

    def read_blob(provider: str, filename: str, index: int) -> bytes:
        reads.append(index)
        return rotated[index]

    outcome = save_back(leases, read_blob)

    assert outcome == {"saved": ["codex", "codex"], "held": []}
    assert reads == [0, 1]
    release_all([lease for _, lease in leases])
    assert _lease(signs, primary, ref="sandbox-2").files == {"auth.json": rotated[0]}
    assert _lease(signs, second, ref="sandbox-3").files == {"auth.json": rotated[1]}


def test_an_unreadable_blob_holds_the_lease_and_marks_the_sign_in_unknown(signs, add_signed_in):
    sign_in_id = add_signed_in("codex")
    lease = _lease(signs, sign_in_id)
    messages: list[str] = []

    def read_blob(provider: str, filename: str, index: int) -> bytes:
        raise OSError("device offline")

    outcome = save_back([(0, lease)], read_blob, log=messages.append)

    assert outcome == {"saved": [], "held": ["codex"]}
    assert any("could not be saved" in message and "OSError" in message for message in messages)
    assert _live_states(signs) == {sign_in_id: "held"}
    assert signs.sign_in(sign_in_id)["state"] == "unknown"


def test_an_empty_blob_is_not_saved_as_a_credential(signs, add_signed_in):
    sign_in_id = add_signed_in("codex")
    lease = _lease(signs, sign_in_id)

    assert save_back([(0, lease)], lambda provider, filename, index: b"") == {"saved": [], "held": ["codex"]}
    assert _live_states(signs) == {sign_in_id: "held"}


def test_a_confirmed_removal_releases_every_lease_after_the_save(signs, add_signed_in):
    sign_in_id = add_signed_in("codex")
    lease = _lease(signs, sign_in_id)
    removed: list[bool] = []

    outcome = settle_removed(
        [(0, lease)],
        read_blob=lambda provider, filename, index: ROTATED,
        remove=lambda: removed.append(True),
        attempted=True,
    )

    assert outcome == {"saved": ["codex"], "held": []}
    assert removed == [True]
    assert _live_states(signs) == {}
    assert signs.sign_in(sign_in_id)["state"] == "ready"


def test_an_unconfirmed_removal_holds_every_lease_because_the_sandbox_may_still_run(signs, add_signed_in):
    codex = add_signed_in("codex")
    opencode = add_signed_in("opencode", identity=None)
    leases = [(0, _lease(signs, codex)), (0, _lease(signs, opencode))]

    def refuse() -> None:
        raise RuntimeError("device did not confirm deletion")

    with pytest.raises(RuntimeError, match="did not confirm"):
        settle_removed(leases, read_blob=lambda provider, filename, index: ROTATED, remove=refuse, attempted=True)

    assert _live_states(signs) == {codex: "held", opencode: "held"}
    assert signs.sign_in(codex)["state"] == "unknown"
    assert signs.sign_in(opencode)["state"] == "ready"


def test_an_attempt_that_never_started_staging_neither_reads_nor_saves(signs, add_signed_in):
    lease = _lease(signs, add_signed_in("codex"))
    reads: list[str] = []

    outcome = settle_removed(
        [(0, lease)],
        read_blob=lambda provider, filename, index: reads.append(filename) or ROTATED,
        remove=lambda: None,
        attempted=False,
    )

    assert outcome == {"saved": [], "held": []}
    assert reads == []
    assert _live_states(signs) == {}


def test_release_all_attempts_every_lease_before_it_raises_an_unexpected_failure():
    released: list[str] = []

    class Unreachable:
        def release(self) -> None:
            raise OSError("database is locked")

    class Reachable:
        def release(self) -> None:
            released.append("reachable")

    with pytest.raises(OSError, match="locked"):
        release_all([Unreachable(), Reachable()])

    assert released == ["reachable"]


def test_release_all_keeps_a_held_lease_until_an_operator_recovers_it(signs, add_signed_in):
    sign_in_id = add_signed_in("codex")
    lease = _lease(signs, sign_in_id)
    hold_all([lease], "unconfirmed")

    release_all([lease])

    assert _live_states(signs) == {sign_in_id: "held"}
    signs.recover(sign_in_id)
    assert _live_states(signs) == {}
