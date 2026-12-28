"""Profile lookup reports every profile's outcome, so a failing or unusable profile never reads as absence.

Modal is mocked at the client and sandbox seams: poll() decides whether a workspace holds a sandbox, and every
terminate() call is recorded so termination reach can be asserted directly.
"""

from unittest.mock import MagicMock

import modal
import pytest

from sandbox.lifecycle import lookup_sandbox, terminate_sandbox
from sandbox.profiles import (
    _CLIENT_CACHE,
    PROFILE_CREDENTIAL_LESS,
    PROFILE_ERROR,
    PROFILE_OK,
    PROFILE_UNKNOWN,
    ProfileConfigError,
    clear_client_cache,
    get_all_clients,
    get_client_for_profile,
    get_profile_status,
)

pytestmark = pytest.mark.slow_sandbox

ALPHA_BETA = """
[alpha]
token_id = "ak-alpha"
token_secret = "as-alpha"
active = true

[beta]
token_id = "ak-beta"
token_secret = "as-beta"
"""

LEGACY = """
[legacy]
token_id = "ak-legacy"
"""

BROKEN = """
[broken]
token_id = "ak-broken"
token_secret = "as-broken"
"""

ACTIVE_LEGACY = """
[alpha]
token_id = "ak-alpha"
token_secret = "as-alpha"

[legacy]
token_id = "ak-legacy"
active = true
"""


class FakeClient:
    def __init__(self, token_id):
        self.token_id = token_id


class FakeSandbox:
    """Stands in for a Modal Sandbox handle; it exists only where its workspace holds it."""

    def __init__(self, workspaces, sandbox_id, token_id):
        self._workspaces = workspaces
        self.object_id = sandbox_id
        self._token_id = token_id

    def poll(self):
        error = self._workspaces.poll_errors.get(self._token_id)
        if error is not None:
            raise error
        if (self._token_id, self.object_id) in self._workspaces.terminated:
            return 0
        if self.object_id in self._workspaces.holds.get(self._token_id, set()):
            return None
        raise modal.exception.NotFoundError("Sandbox not found")

    def terminate(self, wait=True):
        self._workspaces.terminated.append((self._token_id, self.object_id))


class Workspaces:
    def __init__(self, tmp_path, monkeypatch):
        self.holds = {}
        self.poll_errors = {}
        self.client_errors = {}
        self.terminated = []
        self._config = tmp_path / ".modal.toml"
        monkeypatch.setenv("MODAL_CONFIG_PATH", str(self._config))
        monkeypatch.delenv("MODAL_TOKENS", raising=False)
        monkeypatch.delenv("FACTORY_BACKEND_LOCAL", raising=False)
        monkeypatch.setattr(modal.Client, "from_credentials", self._from_credentials)
        monkeypatch.setattr(modal.Client, "from_env", lambda: FakeClient("env"))
        monkeypatch.setattr(modal.Sandbox, "from_id", self._from_id)
        monkeypatch.setattr("sandbox.t3_connect.cleanup_managed_sandbox", lambda sandbox_id: None)

    def use_config(self, *sections):
        self._config.write_text("".join(sections), encoding="utf-8")

    def _from_credentials(self, token_id, token_secret):
        if token_id in self.client_errors:
            raise self.client_errors[token_id]
        return FakeClient(token_id)

    def _from_id(self, sandbox_id, client=None):
        return FakeSandbox(self, sandbox_id, client.token_id)


@pytest.fixture
def workspaces(tmp_path, monkeypatch):
    clear_client_cache()
    state = Workspaces(tmp_path, monkeypatch)
    state.use_config(ALPHA_BETA)
    yield state
    clear_client_cache()


def test_active_profile_holding_the_sandbox_is_its_owning_profile(workspaces):
    workspaces.holds["ak-alpha"] = {"sb-1"}

    sandbox, profile, error = lookup_sandbox("sb-1")

    assert sandbox is not None
    assert (profile, error) == ("alpha", None)


def test_named_profile_holding_the_sandbox_is_its_owning_profile(workspaces):
    workspaces.holds["ak-beta"] = {"sb-2"}

    sandbox, profile, error = lookup_sandbox("sb-2", profile="beta")

    assert sandbox is not None
    assert (profile, error) == ("beta", None)


def test_explicit_profile_names_the_owner_in_another_profile_and_terminates_nothing(workspaces):
    workspaces.holds["ak-beta"] = {"sb-3"}

    sandbox, profile, error = lookup_sandbox("sb-3", profile="alpha")
    result = terminate_sandbox("sb-3", profile="alpha")

    assert sandbox is None
    assert profile == "alpha"
    assert "owned by profile 'beta'" in error
    assert "nothing was terminated or redirected" in error
    assert result["status"] == "error"
    assert workspaces.terminated == []


def test_default_lookup_finds_the_owner_in_another_profile_and_terminates_there(workspaces):
    workspaces.holds["ak-beta"] = {"sb-4"}

    sandbox, profile, error = lookup_sandbox("sb-4")
    result = terminate_sandbox("sb-4")

    assert sandbox is not None
    assert profile == "beta"
    assert error is None
    assert result["status"] == "terminated"
    assert result["profile"] == "beta"
    assert workspaces.terminated == [("ak-beta", "sb-4")]


def test_absent_everywhere_is_not_found_once_every_profile_answered(workspaces):
    sandbox, profile, error = lookup_sandbox("sb-5")

    assert sandbox is None
    assert profile is None
    assert error.startswith("Sandbox sb-5 not found in any profile")
    assert "alpha (ok): not found" in error
    assert "beta (ok): not found" in error
    assert "absence is not proven" not in error


def test_failing_profile_is_reported_with_its_error_and_absence_is_not_claimed(workspaces):
    workspaces.poll_errors["ak-beta"] = RuntimeError("auth failed")

    sandbox, _, error = lookup_sandbox("sb-6")

    assert sandbox is None
    assert "beta (ok): error: auth failed" in error
    assert "alpha (ok): not found" in error
    assert "absence is not proven" in error
    assert "not found in any profile" not in error


def test_failing_preferred_profile_does_not_hide_the_owner(workspaces):
    workspaces.poll_errors["ak-alpha"] = RuntimeError("timeout")
    workspaces.holds["ak-beta"] = {"sb-6b"}

    sandbox, profile, error = lookup_sandbox("sb-6b")

    assert sandbox is not None
    assert profile == "beta"
    assert error is None


def test_profile_that_cannot_build_a_client_is_reported_with_its_error(workspaces):
    workspaces.client_errors["ak-beta"] = RuntimeError("bad token")

    sandbox, _, error = lookup_sandbox("sb-7")

    assert sandbox is None
    assert "beta (client could not be built): error: bad token" in error
    assert "absence is not proven" in error


def test_unknown_named_profile_is_reported_as_not_configured(workspaces):
    sandbox, profile, error = lookup_sandbox("sb-8", profile="ghost")

    assert sandbox is None
    assert profile == "ghost"
    assert "ghost (not configured): error: profile 'ghost' is not configured" in error
    assert "environment client" not in error
    assert "absence is not proven" in error


def test_credential_less_named_profile_is_reported_as_such(workspaces):
    workspaces.use_config(ALPHA_BETA, LEGACY)

    sandbox, profile, error = lookup_sandbox("sb-9", profile="legacy")

    assert sandbox is None
    assert profile == "legacy"
    assert "legacy (no token credentials): error: profile 'legacy' has no token credentials" in error
    assert "environment client" not in error
    assert "absence is not proven" in error


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("alpha", PROFILE_OK),
        ("ghost", PROFILE_UNKNOWN),
        ("legacy", PROFILE_CREDENTIAL_LESS),
        ("broken", PROFILE_ERROR),
    ],
)
def test_profile_status_gives_each_outcome_explicitly(workspaces, name, expected):
    workspaces.use_config(ALPHA_BETA, LEGACY, BROKEN)
    workspaces.client_errors["ak-broken"] = RuntimeError("bad token")

    status = get_profile_status(name)

    assert status.outcome == expected
    assert (status.error is None) == (expected == PROFILE_OK)


def test_client_helpers_never_fall_back_to_the_environment_for_a_named_profile(workspaces):
    workspaces.use_config(ALPHA_BETA, LEGACY)

    with pytest.raises(ProfileConfigError, match="profile 'legacy' has no token credentials"):
        get_client_for_profile("legacy")
    with pytest.raises(ProfileConfigError, match="profile 'ghost' is not configured"):
        get_client_for_profile("ghost")
    assert "legacy" not in get_all_clients()
    assert "default" not in get_all_clients()


def test_termination_still_acts_on_a_sandbox_in_the_preferred_profile(workspaces):
    workspaces.holds["ak-alpha"] = {"sb-12"}

    result = terminate_sandbox("sb-12")

    assert result["status"] == "terminated"
    assert result["profile"] == "alpha"
    assert workspaces.terminated == [("ak-alpha", "sb-12")]


def test_termination_refuses_when_the_named_profile_cannot_be_checked(workspaces):
    workspaces.poll_errors["ak-alpha"] = RuntimeError("timeout")
    workspaces.holds["ak-beta"] = {"sb-13"}

    result = terminate_sandbox("sb-13", profile="alpha")

    assert result["status"] == "error"
    assert workspaces.terminated == []


def test_unnamed_lookup_with_no_configured_profile_finds_the_environment_sandbox(workspaces):
    workspaces.use_config()
    workspaces.holds["env"] = {"sb-env"}

    sandbox, profile, error = lookup_sandbox("sb-env")

    assert sandbox is not None
    assert profile == "default"
    assert error is None


def test_named_lookup_with_no_configured_profile_never_uses_the_environment_client(workspaces):
    workspaces.use_config()
    workspaces.holds["env"] = {"sb-env2"}

    sandbox, profile, error = lookup_sandbox("sb-env2", profile="ghost")

    assert sandbox is None
    assert profile == "ghost"
    assert "ghost (not configured): error: profile 'ghost' is not configured" in error
    assert "absence is not proven" in error


def test_unnamed_target_with_a_credential_less_active_profile_raises_and_never_uses_the_environment(
    workspaces, monkeypatch
):
    workspaces.use_config(ACTIVE_LEGACY)
    from_env = MagicMock(name="from_env")
    monkeypatch.setattr(modal.Client, "from_env", from_env)

    with pytest.raises(ProfileConfigError, match="profile 'legacy' has no token credentials"):
        get_client_for_profile()

    from_env.assert_not_called()
    assert _CLIENT_CACHE == {}


def test_unnamed_target_with_an_unknown_active_profile_raises_and_never_uses_the_environment(workspaces, monkeypatch):
    monkeypatch.setenv("MODAL_PROFILE", "ghost")
    from_env = MagicMock(name="from_env")
    monkeypatch.setattr(modal.Client, "from_env", from_env)

    with pytest.raises(ProfileConfigError, match="profile 'ghost' is not configured"):
        get_client_for_profile()

    from_env.assert_not_called()


def test_unnamed_target_with_a_valid_active_profile_keeps_its_own_client(workspaces, monkeypatch):
    from_env = MagicMock(name="from_env")
    monkeypatch.setattr(modal.Client, "from_env", from_env)

    assert get_client_for_profile().token_id == "ak-alpha"

    from_env.assert_not_called()


def test_named_profiles_are_unchanged_while_the_active_profile_has_no_credentials(workspaces, monkeypatch):
    workspaces.use_config(ACTIVE_LEGACY)
    from_env = MagicMock(name="from_env")
    monkeypatch.setattr(modal.Client, "from_env", from_env)

    assert get_client_for_profile("alpha").token_id == "ak-alpha"
    with pytest.raises(ProfileConfigError, match="profile 'legacy' has no token credentials"):
        get_client_for_profile("legacy")

    from_env.assert_not_called()


def test_unnamed_target_with_no_configured_profile_keeps_the_environment_client(workspaces, monkeypatch):
    workspaces.use_config()
    monkeypatch.setenv("MODAL_PROFILE", "ghost")

    assert get_client_for_profile().token_id == "env"


def test_unnamed_lookup_never_finds_an_environment_sandbox_under_an_unusable_active_profile(workspaces):
    workspaces.use_config(ACTIVE_LEGACY)
    workspaces.holds["env"] = {"sb-under-legacy"}

    sandbox, profile, error = lookup_sandbox("sb-under-legacy")

    assert sandbox is None
    assert profile is None
    assert "legacy (no token credentials): error: profile 'legacy' has no token credentials" in error
    assert "environment client" not in error
    assert "absence is not proven" in error
    assert workspaces.terminated == []


def test_unnamed_lookup_still_finds_the_owner_past_an_unusable_active_profile(workspaces):
    workspaces.use_config(ACTIVE_LEGACY)
    workspaces.holds["ak-alpha"] = {"sb-owned-by-alpha"}

    sandbox, profile, error = lookup_sandbox("sb-owned-by-alpha")

    assert sandbox is not None
    assert (profile, error) == ("alpha", None)
