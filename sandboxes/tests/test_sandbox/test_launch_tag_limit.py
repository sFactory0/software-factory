"""Modal rejects sandboxes with more than 10 tags, so the worst-case launch must stay within that limit."""

from unittest.mock import MagicMock

from sandbox import claude_profiles, codex_profiles
from sandbox.core import LaunchRequest
from sandbox.launcher import SandboxLauncher

MODAL_MAX_SANDBOX_TAGS = 10


def _attach_real_profile(module):
    def prepare(config, request, client, env, volumes, tags):
        profile = module.Profile("C", MagicMock(), False, "in use", tags["instance_name"])
        profile.attach(env, volumes, tags, reserved=True)
        return profile

    return prepare


def test_launch_with_codex_and_claude_profiles_stays_within_modal_tag_limit(tmp_path, monkeypatch):
    sandbox = MagicMock(object_id="sb-tags")
    sandbox.poll.return_value = None
    sandbox.tunnels.return_value = {}
    create = MagicMock(return_value=sandbox)
    monkeypatch.setattr("modal.Sandbox.create", create)
    monkeypatch.setattr("modal.App.lookup", MagicMock())
    monkeypatch.setattr("sandbox.launcher.resolve_factory_credentials", lambda **kw: MagicMock(gh_token=None, extra_env={}))
    monkeypatch.setattr("sandbox._launcher_secrets.build_sandbox_secrets", lambda _: [])
    monkeypatch.setattr("sandbox.launcher.prepare_profile", _attach_real_profile(codex_profiles))
    monkeypatch.setattr("sandbox.launcher.prepare_claude_profile", _attach_real_profile(claude_profiles))
    launcher = SandboxLauncher(repo_root=tmp_path, build_image_fn=MagicMock(),
                               load_pubkey_fn=lambda: "test-key", resolve_provenance_fn=lambda _: {})

    launcher.launch(LaunchRequest(name="tag-test", t3=True, no_t3_persist=True))

    tags = create.call_args.kwargs["tags"]
    assert {"codex_attempt", "claude_attempt"} <= tags.keys()
    assert len(tags) <= MODAL_MAX_SANDBOX_TAGS, sorted(tags)
