"""Regression tests for #760. A per-ID --check whose profile list cannot be loaded is inconclusive, never a crash or
absence. A --terminate or --keep target that the listing does not return fails the command, names the target, and
terminates nothing.

Modal, the profile loader and the listing are mocked at their seams, so no network call is made. These tests sit beside
test_manage_sandboxes.py because that file is at the 500-line budget (ADR 0027).
"""

import io
import json
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

import pytest

from sandbox.lifecycle import probe_sandbox_by_id
from scripts.manage_sandboxes import main as manage_main


def _row(object_id, name=None, running=True):
    return {
        "id": object_id,
        "name": name,
        "running": running,
        "exit_code": None if running else 0,
        "profile": "alpha",
        "app_name": "software-factory",
    }


def _run(argv, listing=(), terminated=()):
    """Runs the CLI with the listing and termination stubbed; returns (exit code, stdout, stderr, terminate mock)."""
    out, err = io.StringIO(), io.StringIO()
    with patch("sys.argv", ["manage_sandboxes.py", *argv]), \
            patch("scripts.manage_sandboxes.get_sandboxes", return_value=list(listing)), \
            patch("scripts.manage_sandboxes.terminate_sandboxes", return_value=list(terminated)) as term, \
            redirect_stdout(out), redirect_stderr(err):
        code = manage_main()
    return code, out.getvalue(), err.getvalue(), term


@pytest.fixture
def unloadable_profiles():
    with patch("sandbox.lifecycle.load_profiles_config", side_effect=RuntimeError("profiles file unreadable")):
        yield


def test_probe_reports_an_unloadable_profile_list_as_inconclusive_with_the_error_named(unloadable_profiles):
    result = probe_sandbox_by_id("sb-probe-1")

    assert result["status"] == "inconclusive"
    assert result["owner_profile"] is None
    [outcome] = result["profiles"]
    assert outcome["outcome"] == "inconclusive"
    assert "profiles file unreadable" in outcome["error"]


def test_check_cli_exits_2_with_inconclusive_json_when_the_profile_list_cannot_be_loaded(unloadable_profiles):
    out = io.StringIO()
    with patch("sys.argv", ["manage_sandboxes.py", "--check", "sb-probe-1"]), redirect_stdout(out):
        code = manage_main()

    assert code == 2
    report = json.loads(out.getvalue())
    assert report["status"] == "inconclusive"
    assert "profiles file unreadable" in report["profiles"][0]["error"]


def test_terminate_of_an_unlisted_id_exits_1_names_it_and_terminates_nothing():
    code, _, err, term = _run(["--terminate", "sb-missing"], listing=[])

    assert code == 1
    assert "sb-missing" in err
    term.assert_not_called()


def test_json_terminate_of_an_unlisted_id_prints_an_unresolved_action_and_exits_1():
    code, out, _, term = _run(["--json", "--terminate", "sb-missing"], listing=[])

    assert code == 1
    report = json.loads(out)
    assert report["action"] == "unresolved"
    assert report["unresolved"] == ["sb-missing"]
    term.assert_not_called()


def test_one_unlisted_target_refuses_the_whole_request_so_a_listed_target_is_not_terminated():
    code, _, err, term = _run(["--terminate", "sb-listed", "sb-missing"], listing=[_row("sb-listed")])

    assert code == 1
    assert "sb-missing" in err
    assert "sb-listed" not in err
    term.assert_not_called()


def test_unlisted_keep_target_refuses_instead_of_terminating_everything_else():
    code, _, err, term = _run(["--keep", "sb-typo"], listing=[_row("sb-real")])

    assert code == 1
    assert "sb-typo" in err
    term.assert_not_called()


def test_terminate_of_a_listed_target_still_terminates_it_and_exits_0():
    code, _, _, term = _run(
        ["--terminate", "sb-listed"],
        listing=[_row("sb-listed")],
        terminated=[{"id": "sb-listed", "status": "terminated"}],
    )

    assert code == 0
    term.assert_called_once_with(["sb-listed"], dry_run=False, profile=None)


def test_terminate_by_instance_name_of_a_listed_sandbox_still_terminates_it_by_id():
    code, _, _, term = _run(
        ["--terminate", "sf-active"],
        listing=[_row("sb-listed", name="sf-active")],
        terminated=[{"id": "sb-listed", "status": "terminated"}],
    )

    assert code == 0
    term.assert_called_once_with(["sb-listed"], dry_run=False, profile=None)


def test_terminate_of_a_listed_but_stopped_sandbox_resolves_and_has_nothing_to_terminate():
    code, out, _, term = _run(["--terminate", "sb-stopped"], listing=[_row("sb-stopped", running=False)])

    assert code == 0
    assert "No matching sandboxes to terminate." in out
    term.assert_not_called()
