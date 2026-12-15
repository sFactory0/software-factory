"""Bind, running sandboxes, and collection: the saved copy goes back before the slot is wiped and freed."""

from sandbox.sign_in_volumes._modal import FINISHED, RUNNING


def test_bind_records_the_sandbox_on_the_copy_and_the_lease(h, launching):
    sign_in_id = h.sign_in("codex", "a@example.test")
    with launching("sb-1") as launch:
        launch.copies.bind("sb-obj-1")
    with h.service.database.read() as conn:
        row = conn.execute("SELECT * FROM sign_in_working_copies").fetchone()
    assert (row["sandbox_name"], row["sandbox_id"], row["bound"], row["slot"]) == ("sb-1", "sb-obj-1", 1, "A")
    assert h.signs.sign_in(sign_in_id)["state"] == "ready"


def test_a_running_sandbox_keeps_its_copy_and_renews_it(h, launching):
    h.sign_in("codex", "a@example.test")
    h.modal.verdicts["sb-1"] = RUNNING
    with launching("sb-1") as launch:
        launch.copies.bind("sb-obj-1")
    assert h.service.reconcile() == {"running": 1}
    assert [row["held"] for row in h.service.status()] == [False]


def test_a_finished_sandbox_saves_then_wipes_then_frees(h, launching):
    sign_in_id = h.sign_in("codex", "a@example.test")
    with launching("sb-1") as launch:
        launch.copies.bind("sb-obj-1")
    volume = h.modal.volumes[("main", "factory-codex-a")]
    volume.files["/codex-home/auth.json"] = b'{"tokens":{"access_token":"rotated-by-the-sandbox"}}'
    h.modal.verdicts["sb-1"] = FINISHED
    assert h.service.reconcile() == {"collected": 1}
    assert h.signs.sign_in(sign_in_id)["state"] == "ready"
    assert "/codex-home/auth.json" not in volume.files  # wiped after the save
    assert h.service.status() == []  # the row is freed
    assert [row["eligible"] for row in h.signs.eligibility("codex")] == [True]


def test_the_saved_copy_is_the_rotated_one(h, launching):
    h.sign_in("codex", "a@example.test")
    with launching("sb-1") as launch:
        launch.copies.bind("sb-obj-1")
    h.modal.volumes[("main", "factory-codex-a")].files["/codex-home/auth.json"] = b'{"tokens":{"rotated":true}}'
    h.modal.verdicts["sb-1"] = FINISHED
    h.service.reconcile()
    lease = h.signs.lease("codex", consumer_kind="host_refresh", consumer_label="check", ttl_seconds=60)
    assert lease.files == {"auth.json": b'{"tokens":{"rotated":true}}'}
    lease.release()
