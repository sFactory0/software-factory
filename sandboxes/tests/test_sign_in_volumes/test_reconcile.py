"""Reconcile settles every copy by its sandbox's state, and leaves a launch in its grace window alone."""

from sandbox.sign_in_volumes._layout import LAUNCH_GRACE_SECONDS
from sandbox.sign_in_volumes._modal import ABSENT, FINISHED, RUNNING
import pytest

pytestmark = pytest.mark.slow_sandbox


def test_an_unbound_copy_inside_the_grace_window_belongs_to_a_launch(h, launching):
    h.sign_in("codex", "a@example.test")
    with launching("sb-1"):
        assert h.service.reconcile() == {"launching": 1}
        assert len(h.service.status()) == 1


def test_an_unbound_copy_past_the_grace_window_is_given_back_without_a_save(h, launching):
    sign_in_id = h.sign_in("codex", "a@example.test")
    with launching("sb-1"):
        h.modal.volumes[("main", "factory-codex-a")].files["/codex-home/auth.json"] = b'{"tokens":{"changed":1}}'
        h.clock.advance(LAUNCH_GRACE_SECONDS + 1)
        assert h.service.reconcile() == {"collected": 1}
    lease = h.signs.lease("codex", consumer_kind="host_refresh", consumer_label="peek", ttl_seconds=60)
    assert b'"changed"' not in lease.files["auth.json"]  # nothing ran, so the stored copy stands
    lease.release()
    assert h.signs.sign_in(sign_in_id)["state"] == "ready"


def test_an_unbound_copy_whose_sandbox_finished_is_saved(h, launching):
    h.sign_in("codex", "a@example.test")
    with launching("sb-1"):
        h.modal.volumes[("main", "factory-codex-a")].files["/codex-home/auth.json"] = b'{"tokens":{"ran":1}}'
        h.modal.verdicts["sb-1"] = FINISHED
        assert h.service.reconcile() == {"collected": 1}
    lease = h.signs.lease("codex", consumer_kind="host_refresh", consumer_label="peek", ttl_seconds=60)
    assert lease.files["auth.json"] == b'{"tokens":{"ran":1}}'
    lease.release()


def test_a_bound_copy_whose_sandbox_is_gone_is_collected(h, launching):
    h.sign_in("codex", "a@example.test")
    with launching("sb-1") as launch:
        launch.copies.bind("sb-obj-1")
    assert h.modal.verdicts.get("sb-1", ABSENT) == ABSENT
    assert h.service.reconcile() == {"collected": 1}


def test_running_copies_are_left_alone_and_reconcile_is_idempotent(h, launching):
    h.sign_in("codex", "a@example.test")
    h.modal.verdicts["sb-1"] = RUNNING
    with launching("sb-1") as launch:
        launch.copies.bind("sb-obj-1")
    assert h.service.reconcile() == {"running": 1}
    assert h.service.reconcile() == {"running": 1}
    assert len(h.service.status()) == 1


def test_a_launch_settles_a_finished_sandbox_before_it_claims(h, launching):
    h.sign_in("codex", "a@example.test")
    with launching("sb-1") as first:
        first.copies.bind("sb-obj-1")
    h.modal.verdicts["sb-1"] = FINISHED
    with launching("sb-2") as second:
        assert second.copies.label("codex") == "A"  # the finished copy was collected and its slot reused
    assert h.modal.liveness_calls
