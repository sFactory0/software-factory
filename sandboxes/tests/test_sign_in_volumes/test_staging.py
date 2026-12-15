"""Staging writes exactly the Sign-in's blobs, owner-only, at the provider home; an incomplete Sign-in writes nothing."""

import pytest

from sandbox.sign_in_volumes import _staging
from sandbox.sign_in_volumes._layout import layout_for
from sign_in_volumes_support import FakeVolume, synthetic_files


def test_codex_blob_is_staged_owner_only_at_the_home(h, launching):
    h.sign_in("codex", "a@example.test")
    with launching("sb-1"):
        volume = h.modal.volumes[("main", "factory-codex-a")]
    assert set(volume.files) == {"/codex-home/auth.json"}
    assert volume.files["/codex-home/auth.json"] == synthetic_files("codex", "a@example.test")["auth.json"]
    assert volume.modes["/codex-home/auth.json"] == 0o600


def test_both_claude_blobs_are_staged(h, launching):
    h.sign_in("claude", "a@example.test")
    with launching("sb-1"):
        volume = h.modal.volumes[("main", "factory-claude-a")]
    assert set(volume.files) == {"/claude-home/.credentials.json", "/claude-home/.claude.json"}
    assert all(mode == 0o600 for mode in volume.modes.values())


def test_an_incomplete_sign_in_writes_nothing(tmp_path):
    volume = FakeVolume("factory-claude-a")
    with pytest.raises(RuntimeError, match="incomplete"):
        _staging.stage(volume, layout_for("claude"), {".credentials.json": b"x"})
    assert volume.files == {}
