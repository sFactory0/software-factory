"""Removal is blocked while a Builder Workspace, running sandbox, or working copy uses the profile, and says which."""


from unittest.mock import MagicMock

import modal
import pytest

from modal_profile_support import ID, OTHER_ID, OTHER_SECRET, SECRET, Rejected, Unavailable, workspace
from sandbox.host_config import ModalProfiles, _modal_usage, _modal_verify
from sandbox.host_config._errors import Conflict

pytestmark = pytest.mark.slow_sandbox


@pytest.fixture
def two(profiles):
    profiles.add("work", ID, SECRET, "dev")
    profiles.add("play", OTHER_ID, OTHER_SECRET)
    return profiles


def test_a_profile_nothing_uses_is_removed(two):
    assert [p["name"] for p in two.remove("play")["profiles"]] == ["work"]


def test_a_builder_workspace_blocks_removal_and_is_named(two):
    two.store.save_app(workspace("a1", profile="play", title="Checkout"))
    with pytest.raises(Conflict, match=r"1 Builder Workspace \(“Checkout”\)"):
        two.remove("play")
    assert "play" in {e.name for e in two.entries()}


def test_a_workspace_with_no_profile_counts_against_the_default_profile(two):
    two.store.save_app(workspace("a1", profile=None, title="Unscoped"))
    two.remove("play")  # not the default: the unscoped workspace runs on "work"
    with pytest.raises(Conflict, match="Builder Workspace"):
        two.remove("work")


def test_a_failed_workspace_and_other_profiles_workspaces_do_not_block(two):
    two.store.save_app(workspace("a1", profile="play", status="failed"))
    two.store.save_app(workspace("a2", profile="work"))
    two.remove("play")


def test_a_running_sandbox_blocks_removal_and_is_counted(two, probe):
    probe.running = 2
    with pytest.raises(Conflict, match="2 running sandboxes"):
        two.remove("play")
    assert probe.asked == ["play"]


def test_a_sandbox_claim_blocks_removal_and_is_named(two, probe):
    probe.claims = ["Codex Sign-in A held by sandbox-1"]
    with pytest.raises(Conflict, match="Sign-in working copy: Codex Sign-in A held by sandbox-1"):
        two.remove("play")


def test_every_blocker_is_listed_together(two, probe):
    two.store.save_app(workspace("a1", profile="play"))
    probe.running, probe.claims = 1, ["Claude Sign-in C held by sandbox-9"]
    with pytest.raises(Conflict) as raised:
        two.remove("play")
    message = str(raised.value)
    assert "Builder Workspace" in message and "1 running sandbox" in message and "Sign-in working copy: Claude Sign-in C" in message


def test_an_unreadable_modal_blocks_removal_without_leaking_the_error(two, probe):
    probe.error = RuntimeError(f"transport failed for {SECRET}")
    with pytest.raises(Conflict, match="could not be completed") as raised:
        two.remove("play")
    assert SECRET not in str(raised.value) and "play" in {e.name for e in two.entries()}


def test_a_token_modal_rejects_cannot_be_in_use_so_removal_proceeds(two, probe):
    probe.error = modal.exception.AuthError("token revoked")
    two.remove("play")
    assert [e.name for e in two.entries()] == ["work"]


def test_a_workspace_created_while_modal_was_read_still_blocks_removal(two, probe):
    class LaunchRacesRemoval(type(probe)):
        def held_claims(self, store, name):
            store.save_app(workspace("racer", profile="play"))
            return []

    racer = LaunchRacesRemoval()
    with pytest.raises(Conflict, match="Builder Workspace"):
        ModalProfiles(two.store, verifier=two._verifier, probe=racer, environ={}).remove("play")
    assert "play" in {e.name for e in two.entries()}


# -- the Modal probe itself, against a fake SDK ---------------------------------------------------------------------

def test_the_probe_counts_running_sandboxes_under_each_live_app_of_the_profiles_environment(two, monkeypatch):
    """The fake takes modal 1.7.1's Sandbox.list keywords only, so an unsupported keyword fails as the SDK does."""
    app_calls, environments = [], []
    running_a, finished_a, running_b = _poll(None), _poll(0), _poll(None)
    by_app = {"ap-1": [running_a, finished_a], "ap-2": [running_b]}

    def sandbox_list(*, app_id=None, tags=None, client=None):
        assert app_id is not None, "the deprecated environment-wide listing must not be used"
        app_calls.append((app_id, client))
        return iter(by_app[app_id])

    environment = MagicMock()
    environment.apps.list.return_value = [MagicMock(app_id="ap-1"), MagicMock(app_id="ap-2")]

    def from_name(name, *, create_if_missing=False, client=None):
        environments.append((name, client))
        return environment

    monkeypatch.setattr("sandbox.profiles.get_client_for_profile", lambda name: f"client-{name}")
    monkeypatch.setattr(modal.Sandbox, "list", staticmethod(sandbox_list))
    monkeypatch.setattr(modal.Environment, "from_name", staticmethod(from_name))
    monkeypatch.setenv("FACTORY_BACKEND_LOCAL", "1")
    from sandbox.apps._store import set_default_store
    set_default_store(two.store)
    assert _modal_usage.ModalProbe().running_sandboxes("work") == 2
    assert environments == [("dev", "client-work")]
    assert app_calls == [("ap-1", "client-work"), ("ap-2", "client-work")]


def _poll(exit_code):
    sb = MagicMock()
    sb.poll.return_value = exit_code
    return sb


def test_the_probe_lists_the_working_copies_the_factory_host_holds(two, monkeypatch):
    from sandbox.apps._store import set_default_store
    from sandbox.sign_in_volumes import WorkingCopies
    from sandbox.sign_in_volumes._claim import ClaimPlan
    from sandbox.sign_ins import SignIns
    from sign_in_volumes_support import FakeModal, synthetic_files

    monkeypatch.setenv("FACTORY_BACKEND_LOCAL", "1")
    set_default_store(two.store)
    signs = SignIns(two.store.database)
    account = signs.create_account("codex", "Work")
    sign_in_id = account["sign_ins"][0]["id"]
    attempt = signs.begin_login(sign_in_id)
    signs.publish_login(sign_in_id, attempt["id"], synthetic_files("codex"), "pat@example.test", "pat@example.test")
    service = WorkingCopies(signs, modal=FakeModal({"work": "dev"}))
    service.claim(ClaimPlan(modal_profile="work", sandbox_name="sandbox-1", sandbox_app="repo", providers=("codex",),
                            prefixes={"codex": "codex-pool"}))
    assert _modal_usage.ModalProbe().held_claims(two.store, "work") == ["Codex Sign-in working copy A held by sandbox-1"]
    assert _modal_usage.ModalProbe().held_claims(two.store, "play") == []


# -- the verify call -----------------------------------------------------------------------------------------------

def hello_raising(error):
    def hello(token_id, token_secret):
        raise error
    return hello


def test_modals_own_client_verify_is_the_call_made(monkeypatch):
    calls = []
    monkeypatch.setattr(modal.Client, "verify", staticmethod(lambda server_url, credentials: calls.append((server_url, credentials))))
    _modal_verify.verify_with_modal(ID, SECRET)
    assert calls == [(modal.config.config["server_url"], (ID, SECRET))]


def test_a_rejected_token_is_reported_with_fixed_text(monkeypatch):
    monkeypatch.setattr(_modal_verify, "_hello", hello_raising(modal.exception.AuthError(f"bad {SECRET}")))
    with pytest.raises(Rejected) as raised:
        _modal_verify.verify_with_modal(ID, SECRET)
    assert SECRET not in str(raised.value) and raised.value.__cause__ is None and raised.value.__suppress_context__


@pytest.mark.parametrize("error", [modal.exception.ConnectionError(f"dns {SECRET}"), OSError(SECRET), RuntimeError(SECRET)])
def test_any_other_failure_is_unavailable_and_logs_only_the_error_type(monkeypatch, caplog, error):
    monkeypatch.setattr(_modal_verify, "_hello", hello_raising(error))
    with pytest.raises(Unavailable) as raised:
        _modal_verify.verify_with_modal(ID, SECRET)
    assert SECRET not in str(raised.value) and SECRET not in caplog.text and type(error).__name__ in caplog.text


def test_a_check_that_never_answers_gives_up(monkeypatch):
    import threading
    release = threading.Event()
    monkeypatch.setattr(_modal_verify, "_hello", lambda token_id, token_secret: release.wait(5))
    monkeypatch.setattr(_modal_verify, "VERIFY_TIMEOUT_SECONDS", 0.05)
    try:
        with pytest.raises(Unavailable, match="did not answer in time"):
            _modal_verify.verify_with_modal(ID, SECRET)
    finally:
        release.set()
