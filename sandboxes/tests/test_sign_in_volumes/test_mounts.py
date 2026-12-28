"""What a sandbox sees: the slot name, the provider home, the mount subpath and the liveness tag, for each provider."""

from sandbox.sign_in_volumes._layout import sandbox_tag
import pytest

pytestmark = pytest.mark.slow_sandbox


def test_codex_is_mounted_at_its_home_from_slot_a(h, launching):
    h.sign_in("codex", "a@example.test")
    with launching("sb-1") as launch:
        assert launch.env["CODEX_PROFILE"] == "A"
        assert launch.env["CODEX_HOME"] == "/root/.codex-profile"
        mount = launch.volumes["/root/.codex-profile"]
        assert mount.sub_path == "/codex-home"
        assert mount.volume.name == "factory-codex-a"
        assert launch.tags[sandbox_tag("codex")] == "sb-1"


def test_claude_is_mounted_at_its_home_from_slot_a(h, launching):
    h.sign_in("claude", "a@example.test")
    with launching("sb-1") as launch:
        assert launch.env["CLAUDE_PROFILE"] == "A"
        assert launch.env["CLAUDE_CONFIG_DIR"] == "/root/.claude-profile"
        mount = launch.volumes["/root/.claude-profile"]
        assert mount.sub_path == "/claude-home"
        assert mount.volume.name == "factory-claude-a"
        assert launch.tags[sandbox_tag("claude")] == "sb-1"


def test_the_retired_slot_b_is_never_created(h, launching):
    h.sign_in("codex", "a@example.test")
    h.sign_in("codex", "b@example.test")
    with launching("sb-1"), launching("sb-2"):
        pass
    names = {name for _, name in h.modal.volumes}
    assert names and not any(name.endswith("-b") for name in names)
    assert {"factory-codex-a", "factory-codex-c"} <= names
