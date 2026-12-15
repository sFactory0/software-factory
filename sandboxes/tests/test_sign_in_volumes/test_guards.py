"""What the Factory Host reports to removal and to the prefix guard: working copies, read from the store only."""

from sandbox.sign_in_volumes import held_for_profile, in_use_under
from sandbox.sign_in_volumes._layout import LAUNCH_GRACE_SECONDS


def test_a_working_copy_is_reported_under_its_prefix_and_profile(h, launching):
    h.sign_in("codex", "a@example.test")
    assert in_use_under(h.service.database, "codex", "factory-codex") is False
    with launching("sb-1"):
        assert in_use_under(h.service.database, "codex", "factory-codex") is True
        assert in_use_under(h.service.database, "codex", "other-prefix") is False
        assert held_for_profile(h.service.database, "main") == ["Codex Sign-in working copy A held by sb-1"]
        assert held_for_profile(h.service.database, "other") == []
    h.clock.advance(LAUNCH_GRACE_SECONDS + 1)  # a launch that never bound is settled once its grace window ends
    h.service.reconcile()
    assert held_for_profile(h.service.database, "main") == []
