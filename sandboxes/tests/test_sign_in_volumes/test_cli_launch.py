"""A CLI launch: the Factory Backend claims, stages and collects; the CLI mounts the slot it was given, bound by token."""

from types import SimpleNamespace

from sandbox.sign_in_volumes import _launch, working_copies_for_launch
from sandbox.sign_in_volumes._layout import sandbox_tag
from sandbox.sign_in_volumes._modal import RUNNING


def test_the_cli_mounts_the_backends_slot_and_binds_and_releases_by_token(h, monkeypatch):
    h.sign_in("codex", "a@example.test")
    monkeypatch.setenv("CODEX_PROFILE_VOLUME_PREFIX", "factory-codex")
    monkeypatch.setenv("CLAUDE_PROFILE_VOLUME_PREFIX", "factory-claude")
    calls = []

    class Backend:
        """The Factory Backend's routes, called in-process: the CLI itself never holds a blob."""

        def __init__(self, config):
            calls.append(("config", sorted(config)))

        def launch(self, body):
            return h.service.claim_for_cli(body)

        def bind(self, token, body):
            return {"bound": h.service.bind(token, body["sandbox_name"], body["sandbox_id"])}

        def release(self, token, body):
            return h.service.release(token)

    monkeypatch.setattr(_launch, "FactoryBackendTransport", Backend)
    monkeypatch.setattr(_launch, "ModalAdapter", lambda: h.modal)
    env, volumes, tags, logs = {}, {}, {"instance_name": "sb-1", "app_name": "repo"}, []
    request = SimpleNamespace(profile=None, sign_ins=None)
    config = {"MODAL_SANDBOX_ENDPOINT_URL": "https://factory.example.test", "WEB_UI_USERNAME": "u", "WEB_UI_PASSWORD": "p"}

    with working_copies_for_launch(config, request, None, env, volumes, tags, logs.append, in_process=False) as copies:
        assert env["CODEX_PROFILE"] == "A"
        assert volumes["/root/.codex-profile"].sub_path == "/codex-home"
        assert tags[sandbox_tag("codex")] == "sb-1"
        assert logs == [
            "Codex Sign-in: Sign-in 1",
            "Claude Sign-in: none (none_configured)",
            "Antigravity Sign-in: none (factory_host_only)",
            "OpenCode Sign-in: none (factory_host_only)",
        ]
        copies.bind("sb-obj-1")
    h.modal.verdicts["sb-1"] = RUNNING
    assert h.service.status()[0]["bound"] is True
    assert calls[0][0] == "config"


def test_a_cli_launch_that_fails_releases_its_token(h, monkeypatch):
    h.sign_in("codex", "a@example.test")
    monkeypatch.setenv("CODEX_PROFILE_VOLUME_PREFIX", "factory-codex")
    monkeypatch.setenv("CLAUDE_PROFILE_VOLUME_PREFIX", "factory-claude")
    released = []

    class Backend:
        def __init__(self, config):
            pass

        def launch(self, body):
            return h.service.claim_for_cli(body)

        def release(self, token, body):
            released.append(token)
            return h.service.release(token)

    monkeypatch.setattr(_launch, "FactoryBackendTransport", Backend)
    monkeypatch.setattr(_launch, "ModalAdapter", lambda: h.modal)
    config = {"MODAL_SANDBOX_ENDPOINT_URL": "https://factory.example.test", "WEB_UI_USERNAME": "u", "WEB_UI_PASSWORD": "p"}
    request = SimpleNamespace(profile=None, sign_ins=None)
    try:
        with working_copies_for_launch(config, request, None, {}, {}, {"instance_name": "sb-1", "app_name": "repo"},
                                       lambda line: None, in_process=False):
            raise RuntimeError("create failed")
    except RuntimeError:
        pass
    assert len(released) == 1
    assert h.service.status() == []
