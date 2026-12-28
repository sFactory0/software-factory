"""Listing failures are reported, not dropped: a stopped sandbox keeps its instance name, and a profile that cannot
build a client or list sandboxes is named in the warning list. The profile a listing names is the one it queried, even
when the profile list cannot be read (#939).

Modal is mocked at the client and Sandbox.list seams, so no network call is made. These tests sit beside
test_manage_sandboxes.py because that file is at the 500-line budget (ADR 0027).
"""

import io
import json
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import MagicMock, patch

import modal
import pytest

from sandbox.lifecycle import clear_sandbox_metadata_cache, get_sandboxes
from sandbox.profiles import clear_client_cache
from scripts.manage_sandboxes import main as manage_main

pytestmark = pytest.mark.slow_sandbox

PROFILES = {
    "alpha": {"token_id": "ak-alpha", "token_secret": "as-alpha"},
    "beta": {"token_id": "ak-beta", "token_secret": "as-beta"},
}
PROFILES_LINE = "Profiles: active profile 'alpha' only; not queried: beta. Pass --profile all to list every profile."


@pytest.fixture(autouse=True)
def _fresh_caches():
    clear_sandbox_metadata_cache()
    clear_client_cache()
    yield
    clear_sandbox_metadata_cache()
    clear_client_cache()


class FakeClient:
    def __init__(self, token_id):
        self.token_id = token_id


def _stopped_sandbox(object_id, tags):
    sb = MagicMock(spec=["object_id", "poll", "get_tags", "exec", "_app_id"])
    sb.object_id = object_id
    sb.poll.return_value = 0
    sb._app_id = "ap-1"
    sb.get_tags.return_value = tags
    return sb


def _running_sandbox(object_id, tags):
    sb = MagicMock(spec=["object_id", "poll", "get_tags", "exec", "tunnels", "_app_id"])
    sb.object_id = object_id
    sb.poll.return_value = None
    sb._app_id = "ap-1"
    sb.get_tags.return_value = tags
    sb.tunnels.return_value = {}
    return sb


@patch("modal.Sandbox.list")
def test_stopped_sandbox_row_reads_its_instance_name_tag_without_exec(mock_list, no_profile_environment):
    sb = _stopped_sandbox(
        "sb-stopped-named",
        {"instance_name": "software-factory-286b1142", "app_name": "software-factory"},
    )
    mock_list.return_value = [sb]

    results = get_sandboxes(all_apps=True)

    assert results[0]["running"] is False
    assert results[0]["name"] == "software-factory-286b1142"
    sb.exec.assert_not_called()


@patch("modal.Sandbox.list")
def test_stopped_untagged_sandbox_has_no_name_and_never_execs(mock_list, no_profile_environment):
    sb = _stopped_sandbox("sb-stopped-untagged", {})
    mock_list.return_value = [sb]

    results = get_sandboxes(all_apps=True)

    assert results[0]["name"] is None
    sb.exec.assert_not_called()


def _environment(*app_ids, error=None):
    """Stands in for the Environment: `apps.list()` returns one live App per id, or raises `error`."""
    environment = MagicMock()
    if error is not None:
        environment.apps.list.side_effect = error
    else:
        environment.apps.list.return_value = [MagicMock(app_id=app_id) for app_id in app_ids]
    return environment


def _run_cli_across_profiles(
    argv, list_fails_for=None, client_fails_for=None, apps=("ap-1",), alpha_sandboxes_by_app=None, app_lookup=None
):
    """Runs the real CLI listing over two profiles; the alpha profile holds one running sandbox.

    `alpha_sandboxes_by_app` maps each App id to the rows alpha lists under it, replacing that one sandbox.
    `app_lookup` stands in for modal.App.lookup, which a listing scoped to one App (no --all-apps) calls.
    Returns (stdout, stderr).
    """
    running = _running_sandbox(
        "sb-alpha",
        {"instance_name": "software-factory-alpha", "app_name": "software-factory"},
    )

    def from_credentials(token_id, token_secret):
        if token_id == client_fails_for:
            raise RuntimeError("bad token")
        return FakeClient(token_id)

    def sandbox_list(client=None, app_id=None):
        if client.token_id == list_fails_for:
            raise RuntimeError("listing unavailable")
        if client.token_id != "ak-alpha":
            return []
        if alpha_sandboxes_by_app is None:
            return [running]
        if app_id is None:
            raise AssertionError("the environment-wide Sandbox.list is deprecated and must not be called")
        return alpha_sandboxes_by_app.get(app_id, [])

    out, err = io.StringIO(), io.StringIO()
    with patch("sys.argv", ["manage_sandboxes.py", *argv]), \
            patch("sandbox.profiles.load_profiles_config", return_value=PROFILES), \
            patch("sandbox._profile_listing.load_profiles_config", return_value=PROFILES), \
            patch("modal.Client.from_credentials", side_effect=from_credentials), \
            patch("modal.Client.from_env", return_value=FakeClient("env")), \
            patch("modal.Environment.from_context", return_value=_environment(*apps)), \
            patch("modal.Sandbox.list", side_effect=sandbox_list), \
            patch("modal.App.lookup", side_effect=app_lookup), \
            redirect_stdout(out), redirect_stderr(err):
        manage_main()
    return out.getvalue(), err.getvalue()


def test_failed_sandbox_list_for_one_profile_is_a_text_warning():
    out, err = _run_cli_across_profiles(
        ["--profile", "all", "--all-apps", "--list"], list_fails_for="ak-beta"
    )

    assert "  sb-alpha [software-factory-alpha] (alpha): RUNNING" in out
    assert (
        "Warning: sandbox listing failed for profile 'beta' (listing unavailable); "
        "its sandboxes are missing from this listing."
    ) in out
    assert err == ""


def test_failed_sandbox_list_keeps_json_stdout_a_bare_list_and_warns_on_stderr():
    out, err = _run_cli_across_profiles(
        ["--profile", "all", "--all-apps", "--json"], list_fails_for="ak-beta"
    )

    rows = json.loads(out)
    assert isinstance(rows, list)
    assert [row["id"] for row in rows] == ["sb-alpha"]
    assert "sandbox listing failed for profile 'beta' (listing unavailable)" in err
    assert "Scope:" not in err


def test_profile_whose_client_cannot_be_built_is_a_text_warning():
    out, _ = _run_cli_across_profiles(
        ["--profile", "all", "--all-apps", "--list"], client_fails_for="ak-beta"
    )

    assert "sb-alpha [software-factory-alpha] (alpha): RUNNING" in out
    assert (
        "Warning: client creation failed for profile 'beta' (bad token); "
        "its sandboxes are missing from this listing."
    ) in out


def test_no_profile_and_failing_environment_client_is_recorded_under_default():
    failures = []
    with patch("sandbox.profiles.load_profiles_config", return_value={}), \
            patch("sandbox._profile_listing.load_profiles_config", return_value={}), \
            patch("modal.Client.from_env", side_effect=RuntimeError("no Modal token")):
        rows = get_sandboxes(profile="all", lookup_failures=failures)

    assert rows == []
    assert failures == [{"profile": "default", "step": "client creation", "error": "no Modal token"}]


def test_no_profile_and_failing_environment_client_is_a_text_warning():
    out = io.StringIO()
    with patch("sys.argv", ["manage_sandboxes.py", "--profile", "all", "--list"]), \
            patch("sandbox.profiles.load_profiles_config", return_value={}), \
            patch("sandbox._profile_listing.load_profiles_config", return_value={}), \
            patch("modal.Client.from_env", side_effect=RuntimeError("no Modal token")), \
            redirect_stdout(out), redirect_stderr(io.StringIO()):
        manage_main()

    assert (
        "Warning: client creation failed for profile 'default' (no Modal token); "
        "its sandboxes are missing from this listing."
    ) in out.getvalue()


def test_configured_profiles_that_all_fail_show_no_default_row():
    failures = []
    with patch("sandbox.profiles.load_profiles_config", return_value={"work": {"token_id": "ak-w"}}), \
            patch("sandbox._profile_listing.load_profiles_config", return_value={"work": {"token_id": "ak-w"}}), \
            patch("modal.Client.from_env", side_effect=RuntimeError("no Modal token")) as from_env:
        rows = get_sandboxes(profile="all", lookup_failures=failures)

    assert rows == []
    assert all(failure["profile"] != "default" for failure in failures)
    assert [failure["profile"] for failure in failures] == ["work"]
    from_env.assert_not_called()


def test_default_listing_queries_only_the_active_profile_and_names_the_others(monkeypatch):
    monkeypatch.delenv("MODAL_PROFILE", raising=False)
    running_alpha = _running_sandbox(
        "sb-alpha", {"instance_name": "software-factory-alpha", "app_name": "software-factory"}
    )
    running_beta = _running_sandbox(
        "sb-beta", {"instance_name": "software-factory-beta", "app_name": "software-factory"}
    )
    queried = []

    def sandbox_list(client=None, app_id=None):
        queried.append(client.token_id)
        return [running_alpha] if client.token_id == "ak-alpha" else [running_beta]

    out = io.StringIO()
    with patch("sys.argv", ["manage_sandboxes.py", "--list"]), \
            patch("sandbox.profiles.load_profiles_config", return_value=PROFILES), \
            patch("sandbox._profile_listing.load_profiles_config", return_value=PROFILES), \
            patch("modal.Client.from_credentials", side_effect=lambda token_id, token_secret: FakeClient(token_id)), \
            patch("modal.App.lookup", return_value=MagicMock(app_id="ap-1")), \
            patch("modal.Sandbox.list", side_effect=sandbox_list), \
            redirect_stdout(out), redirect_stderr(io.StringIO()):
        manage_main()

    text = out.getvalue()
    assert "Active Sandboxes [Active Profile: alpha] (1 running / 1 total):" in text
    assert PROFILES_LINE in text.splitlines()
    assert "sb-beta" not in text
    assert queried == ["ak-alpha"]


def test_all_profiles_listing_names_no_unqueried_profile():
    out, _ = _run_cli_across_profiles(["--profile", "all", "--all-apps", "--list"])

    assert "not queried" not in out


def test_all_apps_json_lists_each_live_app_and_keeps_a_stopped_sandbox_under_its_app_name():
    running = _running_sandbox("sb-alpha", {"instance_name": "software-factory-alpha", "app_name": "software-factory"})
    stopped = _stopped_sandbox("sb-stopped", {"instance_name": "resumed-sandbox-abc", "app_name": "resumed-sandbox"})

    out, err = _run_cli_across_profiles(
        ["--profile", "all", "--all-apps", "--json"],
        apps=("ap-1", "ap-2"),
        alpha_sandboxes_by_app={"ap-1": [running], "ap-2": [stopped]},
    )

    rows = {row["id"]: row for row in json.loads(out)}
    assert rows["sb-alpha"]["running"] is True
    assert rows["sb-stopped"]["running"] is False
    assert rows["sb-stopped"]["app_name"] == "resumed-sandbox"
    assert err == ""


def test_failed_app_enumeration_is_recorded_as_a_sandbox_listing_failure(monkeypatch):
    monkeypatch.delenv("MODAL_PROFILE", raising=False)
    failures = []
    with patch("sandbox.profiles.load_profiles_config", return_value=PROFILES), \
            patch("modal.Client.from_credentials", side_effect=lambda token_id, token_secret: FakeClient(token_id)), \
            patch("modal.Environment.from_context", return_value=_environment(error=RuntimeError("apps unavailable"))):
        rows = get_sandboxes(all_apps=True, profile="alpha", lookup_failures=failures)

    assert rows == []
    assert failures == [{"profile": "alpha", "step": "sandbox listing", "error": "apps unavailable"}]


def test_profile_without_the_app_is_an_empty_profile_and_prints_no_warning():
    """A NotFound App lookup is an empty profile, as in cost lookups: no warning is printed for beta."""
    def app_lookup(name, client=None):
        if client.token_id == "ak-beta":
            raise modal.exception.NotFoundError("App 'software-factory' not found")
        return MagicMock(app_id="ap-1")

    out, err = _run_cli_across_profiles(["--profile", "all", "--list"], app_lookup=app_lookup)

    assert "  sb-alpha [software-factory-alpha] (alpha): RUNNING" in out
    assert "Warning:" not in out
    assert err == ""


@pytest.fixture
def no_profile_environment(monkeypatch):
    """No Modal Profile is configured: the environment client is used, and its Environment lists the App ap-1."""
    monkeypatch.delenv("MODAL_PROFILE", raising=False)
    with patch("sandbox.profiles.load_profiles_config", return_value={}), \
            patch("modal.Client.from_env", return_value=FakeClient("env")), \
            patch("modal.Environment.from_context", return_value=_environment("ap-1")):
        yield


@patch("modal.Sandbox.list")
def test_get_sandboxes_all_apps_includes_snapshots(mock_list, no_profile_environment):
    sb_repo = MagicMock()
    sb_repo.object_id = "sb-repo"
    sb_repo.poll.return_value = None
    sb_repo.get_tags.return_value = {"instance_name": "software-factory-123", "app_name": "software-factory"}

    sb_snap = MagicMock()
    sb_snap.object_id = "sb-snap"
    sb_snap.poll.return_value = None
    sb_snap.get_tags.return_value = {"instance_name": "resumed-snapshot-abc", "app_name": "resumed-snapshot"}

    mock_list.return_value = [sb_repo, sb_snap]

    results = get_sandboxes(all_apps=True)
    assert len(results) == 2
    assert results[0]["name"] == "software-factory-123"
    assert results[0]["app_name"] == "software-factory"
    assert results[1]["name"] == "resumed-snapshot-abc"
    assert results[1]["app_name"] == "resumed-snapshot"


@patch("modal.Sandbox.list")
def test_get_sandboxes_all_apps_stopped_uses_tagged_app_name(mock_list, no_profile_environment):
    # The spec mirrors a real Sandbox handle: the App id is only on _app_id.
    sb_stopped = MagicMock(spec=["object_id", "poll", "get_tags", "exec", "_app_id"])
    sb_stopped.object_id = "sb-resumed"
    sb_stopped.poll.return_value = 0
    sb_stopped._app_id = "ap-1"
    sb_stopped.get_tags.return_value = {"instance_name": "resumed-sandbox-abc", "app_name": "resumed-sandbox"}
    mock_list.return_value = [sb_stopped]

    results = get_sandboxes(all_apps=True)
    assert results[0]["running"] is False
    assert results[0]["app_name"] == "resumed-sandbox"
    sb_stopped.exec.assert_not_called()


@patch("modal.Sandbox.list")
def test_get_sandboxes_all_apps_stopped_untagged_falls_back_to_app_id(mock_list, no_profile_environment):
    sb_stopped = MagicMock(spec=["object_id", "poll", "get_tags", "exec", "_app_id"])
    sb_stopped.object_id = "sb-untagged"
    sb_stopped.poll.return_value = 0
    sb_stopped._app_id = "ap-2"
    sb_stopped.get_tags.return_value = {"instance_name": "legacy-sandbox-xyz"}
    mock_list.return_value = [sb_stopped]

    results = get_sandboxes(all_apps=True)
    assert results[0]["app_name"] == "ap-2"
    sb_stopped.exec.assert_not_called()


@pytest.fixture
def unreadable_profile_list(monkeypatch):
    """The profile list cannot be read: every loader call raises, and no active profile comes from the store or the environment."""
    monkeypatch.delenv("MODAL_PROFILE", raising=False)
    unreadable = RuntimeError("profiles file unreadable")
    with patch("sandbox.profiles._stored_profiles", return_value=None), \
            patch("sandbox.profiles.load_profiles_config", side_effect=unreadable), \
            patch("sandbox._profile_listing.load_profiles_config", side_effect=unreadable), \
            patch("sandbox._sandbox_lookup.load_profiles_config", side_effect=unreadable):
        yield


def _run_unreadable(argv):
    out, err = io.StringIO(), io.StringIO()
    with patch("sys.argv", ["manage_sandboxes.py", *argv]), redirect_stdout(out), redirect_stderr(err):
        code = manage_main()
    return code, out.getvalue(), err.getvalue()


@pytest.mark.parametrize(("argv", "code"), [
    (["--list"], 0),
    (["--list", "--json"], 0),
    (["--profile", "all", "--list"], 0),
    (["--profile", "all", "--json"], 0),
    (["--terminate", "sb-1"], 1),
])
def test_an_unreadable_profile_list_is_a_named_failure_on_every_listing_path(argv, code, unreadable_profile_list):
    result, out, err = _run_unreadable(argv)

    assert result == code
    assert "profiles file unreadable" in out + err
    assert "Warning:" in out + err
    if "--json" in argv:
        assert json.loads(out) == []


def test_text_listing_says_other_profiles_are_not_known_when_the_profile_list_cannot_be_read(unreadable_profile_list):
    code, out, _ = _run_unreadable(["--list"])

    assert code == 0
    assert "Active Sandboxes [Active Profile: default] (0 running / 0 total):" in out
    assert "the configured profile list could not be read" in out


@pytest.fixture
def unreadable_profile_list_with_active_profile(monkeypatch):
    """MODAL_PROFILE names the active profile and the profile list cannot be read, so that profile is still known."""
    monkeypatch.setenv("MODAL_PROFILE", "alpha")
    unreadable = RuntimeError("profiles file unreadable")
    with patch("sandbox.profiles._stored_profiles", return_value=None), \
            patch("sandbox.profiles.load_profiles_config", side_effect=unreadable), \
            patch("sandbox._profile_listing.load_profiles_config", side_effect=unreadable), \
            patch("sandbox._sandbox_lookup.load_profiles_config", side_effect=unreadable):
        yield


@pytest.mark.parametrize("argv", [["--list"], ["--terminate", "sb-missing"], ["--keep", "sb-missing"]])
def test_unreadable_profile_list_names_the_active_profile_in_the_profiles_note(
    argv, unreadable_profile_list_with_active_profile
):
    _, out, err = _run_unreadable(argv)

    assert (
        "Profiles: active profile 'alpha'; the configured profile list could not be read, so other profiles may not be "
        "queried. Pass --profile all to list every profile."
    ) in (out + err).splitlines()
    assert "[Active Profile: default]" not in out + err


def test_unreadable_profile_list_listing_header_names_the_active_profile(unreadable_profile_list_with_active_profile):
    _, out, _ = _run_unreadable(["--list"])

    assert "Active Sandboxes [Active Profile: alpha] (0 running / 0 total):" in out
