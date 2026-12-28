"""A launch that fails gives its copies back unless the sandbox exists; a bound launch keeps them to be collected later."""

import pytest

from sandbox.sign_in_volumes._modal import FINISHED, RUNNING

pytestmark = pytest.mark.slow_sandbox


def test_a_failure_before_bind_gives_the_copy_back(h, launching):
    h.sign_in("codex", "a@example.test")
    with pytest.raises(RuntimeError, match="create failed"):
        with launching("sb-1"):
            raise RuntimeError("create failed")
    assert h.service.status() == []
    assert [row["eligible"] for row in h.signs.eligibility("codex")] == [True]
    assert h.modal.volumes[("main", "factory-codex-a")].files == {}


def test_a_sandbox_that_exists_despite_the_failure_keeps_its_copy(h, launching):
    h.sign_in("codex", "a@example.test")
    h.modal.verdicts["sb-1"] = RUNNING
    with pytest.raises(RuntimeError):
        with launching("sb-1"):
            raise RuntimeError("create raised after the sandbox was made")
    rows = h.service.status()
    assert [(row["sandbox"], row["bound"]) for row in rows] == [("sb-1", False)]
    assert [row["eligible"] for row in h.signs.eligibility("codex")] == [False]


def test_a_failure_after_bind_keeps_the_copy_for_collection(h, launching):
    h.sign_in("codex", "a@example.test")
    with pytest.raises(RuntimeError):
        with launching("sb-1") as launch:
            launch.copies.bind("sb-obj-1")
            raise RuntimeError("wait for startup failed")
    h.modal.verdicts["sb-1"] = FINISHED
    assert h.service.reconcile() == {"collected": 1}


def test_a_staging_failure_leaves_no_lease_behind(h, launching, monkeypatch):
    h.sign_in("codex", "a@example.test")

    def broken(volume, layout, files):
        raise OSError("volume write refused")

    monkeypatch.setattr("sandbox.sign_in_volumes._claim.stage", broken)
    with pytest.raises(OSError):
        with launching("sb-1"):
            pass
    assert h.service.status() == []
    assert [row["eligible"] for row in h.signs.eligibility("codex")] == [True]
