"""Listing failures are reported, not dropped: a stopped sandbox keeps its instance name, and a profile that cannot
build a client or list sandboxes is named in the warning list.

Modal is mocked at the client and Sandbox.list seams, so no network call is made. These tests sit beside
test_manage_sandboxes.py because that file is at the 500-line budget (ADR 0027).
"""

import io
import json
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import MagicMock, patch

import pytest

from sandbox.lifecycle import clear_sandbox_metadata_cache, get_sandboxes
from sandbox.profiles import clear_client_cache
from scripts.manage_sandboxes import main as manage_main

PROFILES = {
    "alpha": {"token_id": "ak-alpha", "token_secret": "as-alpha"},
    "beta": {"token_id": "ak-beta", "token_secret": "as-beta"},
}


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
def test_stopped_sandbox_row_reads_its_instance_name_tag_without_exec(mock_list):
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
def test_stopped_untagged_sandbox_has_no_name_and_never_execs(mock_list):
    sb = _stopped_sandbox("sb-stopped-untagged", {})
    mock_list.return_value = [sb]

    results = get_sandboxes(all_apps=True)

    assert results[0]["name"] is None
    sb.exec.assert_not_called()


def _run_cli_across_profiles(argv, list_fails_for=None, client_fails_for=None):
    """Runs the real CLI listing over two profiles; the alpha profile holds one running sandbox.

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
        return [running] if client.token_id == "ak-alpha" else []

    out, err = io.StringIO(), io.StringIO()
    with patch("sys.argv", ["manage_sandboxes.py", *argv]), \
            patch("sandbox.profiles.load_profiles_config", return_value=PROFILES), \
            patch("sandbox.lifecycle.load_profiles_config", return_value=PROFILES), \
            patch("modal.Client.from_credentials", side_effect=from_credentials), \
            patch("modal.Client.from_env", return_value=FakeClient("env")), \
            patch("modal.Sandbox.list", side_effect=sandbox_list), \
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
