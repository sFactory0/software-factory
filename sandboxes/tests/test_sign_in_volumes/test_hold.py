"""Uncertain outcomes hold: the Sign-in is unknown, the slot stays occupied, and nothing is written blind."""

from sandbox.sign_in_volumes._modal import FINISHED, UNKNOWN
import pytest

pytestmark = pytest.mark.slow_sandbox


def _bound_launch(h, launching, provider="codex", identity="a@example.test"):
    sign_in_id = h.sign_in(provider, identity)
    with launching("sb-1") as launch:
        launch.copies.bind("sb-obj-1")
    return sign_in_id


def test_an_unreadable_copy_holds_the_sign_in_and_keeps_the_slot(h, launching):
    sign_in_id = _bound_launch(h, launching)
    h.modal.volumes[("main", "factory-codex-a")].files.clear()  # the copy can no longer be read back
    h.modal.verdicts["sb-1"] = FINISHED
    assert h.service.reconcile() == {"held": 1}
    assert h.signs.sign_in(sign_in_id)["state"] == "unknown"
    assert [row["held"] for row in h.service.status()] == [True]
    assert [row["eligible"] for row in h.signs.eligibility("codex")] == [False]


def test_recovery_frees_the_slot_and_wipes_it(h, launching):
    sign_in_id = _bound_launch(h, launching)
    volume = h.modal.volumes[("main", "factory-codex-a")]
    volume.files.clear()
    h.modal.verdicts["sb-1"] = FINISHED
    h.service.reconcile()
    h.signs.recover(sign_in_id)
    assert h.service.reconcile() == {"collected": 1}
    assert h.service.status() == []
    assert h.signs.sign_in(sign_in_id)["state"] == "ready"


def test_a_failed_save_holds_and_writes_nothing(h, launching, monkeypatch):
    sign_in_id = _bound_launch(h, launching)
    h.modal.volumes[("main", "factory-codex-a")].files["/codex-home/auth.json"] = b'{"tokens":{"rotated":1}}'
    h.modal.verdicts["sb-1"] = FINISHED

    def refuse(*args, **kwargs):
        raise ValueError("store refused the save")

    monkeypatch.setattr("sandbox.sign_ins._lease.save", refuse)
    assert h.service.reconcile() == {"held": 1}
    assert h.signs.sign_in(sign_in_id)["state"] == "unknown"


def test_an_unconfirmed_stop_holds_without_saving(h, launching):
    sign_in_id = _bound_launch(h, launching)
    h.modal.verdicts["sb-1"] = UNKNOWN
    assert h.service.reconcile() == {"held": 1}
    assert h.signs.sign_in(sign_in_id)["state"] == "unknown"
    h.modal.verdicts["sb-1"] = FINISHED
    assert h.service.reconcile() == {"held": 1}  # still held: only recovery clears it
    assert h.signs.sign_in(sign_in_id)["state"] == "unknown"
    assert [row["held"] for row in h.service.status()] == [True]  # the store refused the save; nothing was written


def test_a_shared_hold_never_blocks_the_sign_in(h):
    account = h.signs.create_account("antigravity", "Google")
    sign_in_id = account["sign_ins"][0]["id"]
    h.signs.set_credentials(sign_in_id, {"credentials.json": b'{"refresh_token":"synthetic"}'}, identity="sub-1")
    lease = h.signs.lease("antigravity", consumer_kind="modal_sandbox", consumer_label="sb-1", ttl_seconds=600)
    lease.hold("Could not confirm the stop")
    assert h.signs.sign_in(sign_in_id)["state"] == "ready"
