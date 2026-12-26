"""Regression tests for #760 and #871. A per-ID --check whose profile list cannot be loaded is inconclusive, never a
crash or absence, and a malformed or unreadable profile configuration is named rather than read as "no configured
profiles". A --terminate or --keep target that the listing does not return fails the command, names the target, and
terminates nothing. Their text and --json output name the profile scope they queried and left out (#939).

Modal, the profile loader and the listing are mocked at their seams, so no network call is made. These tests sit beside
test_manage_sandboxes.py because that file is at the 500-line budget (ADR 0027).
"""

import io
import json
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

import modal
import pytest

from sandbox.lifecycle import probe_sandbox_by_id, terminate_sandbox
from sandbox.profiles import load_profiles_config, parse_modal_tokens_data
from scripts.manage_sandboxes import main as manage_main

PROFILES_LINE = "Profiles: active profile 'alpha' only; not queried: beta. Pass --profile all to list every profile."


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
    with patch("sandbox._sandbox_lookup.load_profiles_config", side_effect=RuntimeError("profiles file unreadable")):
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


# A synthetic token secret. No probe output may contain it, whatever the configuration source got wrong (#871).
SENTINEL = "as-sentinel-7f3c9e"


@pytest.fixture
def offline_profiles(monkeypatch, tmp_path):
    """No host store, no MODAL_TOKENS or MODAL_PROFILE, and a modal configuration file at a temporary path.

    Yields that path and the Modal calls the probe would make; a malformed configuration must never reach them.
    """
    monkeypatch.delenv("MODAL_TOKENS", raising=False)
    monkeypatch.delenv("MODAL_PROFILE", raising=False)
    config = tmp_path / "modal.toml"
    monkeypatch.setenv("MODAL_CONFIG_PATH", str(config))
    with patch("sandbox.profiles._stored_profiles", return_value=None), \
            patch("modal.Client.from_credentials") as from_credentials, \
            patch("modal.Sandbox.from_id") as from_id:
        yield config, from_credentials, from_id


def test_probe_names_a_malformed_modal_config_instead_of_reporting_no_profiles(offline_profiles):
    config, from_credentials, from_id = offline_profiles
    config.write_text(
        f'[alpha]\ntoken_id = "ak-alpha"\ntoken_secret = "{SENTINEL}"\nnot a valid line\n', encoding="utf-8"
    )

    result = probe_sandbox_by_id("sb-probe-1")

    assert result["status"] == "inconclusive"
    [outcome] = result["profiles"]
    assert outcome["profile"] is None
    assert outcome["outcome"] == "inconclusive"
    assert str(config) in outcome["error"]
    assert "TOMLDecodeError at line 4" in outcome["error"]
    assert "no configured profiles" not in outcome["error"]
    assert SENTINEL not in json.dumps(result)
    from_credentials.assert_not_called()
    from_id.assert_not_called()


def test_probe_names_malformed_modal_tokens_when_no_other_source_supplies_profiles(offline_profiles, monkeypatch):
    _, from_credentials, from_id = offline_profiles
    monkeypatch.setenv("MODAL_TOKENS", f'[{{"name": "alpha", "token_id": "ak-alpha", "token_secret": "{SENTINEL}"')

    result = probe_sandbox_by_id("sb-probe-1")

    assert result["status"] == "inconclusive"
    [outcome] = result["profiles"]
    assert "MODAL_TOKENS could not be parsed as JSON (JSONDecodeError at line 1" in outcome["error"]
    assert "no configured profiles" not in outcome["error"]
    assert SENTINEL not in json.dumps(result)
    from_credentials.assert_not_called()
    from_id.assert_not_called()


def test_probe_with_no_configuration_still_reports_no_configured_profiles(offline_profiles):
    result = probe_sandbox_by_id("sb-probe-1")

    assert result["status"] == "inconclusive"
    assert result["profiles"] == [{"profile": None, "outcome": "inconclusive", "error": "no configured profiles"}]


def test_malformed_modal_tokens_falls_through_to_a_valid_config_file_without_an_error(offline_profiles, monkeypatch):
    config, from_credentials, from_id = offline_profiles
    monkeypatch.setenv("MODAL_TOKENS", "not json")
    config.write_text('[alpha]\ntoken_id = "ak-alpha"\ntoken_secret = "as-alpha"\n', encoding="utf-8")
    from_id.side_effect = modal.exception.NotFoundError("no such sandbox")

    result = probe_sandbox_by_id("sb-probe-1")

    assert result["status"] == "absent"
    assert result["profiles"] == [{"profile": "alpha", "outcome": "not_found"}]
    from_credentials.assert_called_once_with("ak-alpha", "as-alpha")


def test_lenient_loaders_still_return_no_profiles_for_a_malformed_configuration(offline_profiles, monkeypatch):
    config, _, _ = offline_profiles
    config.write_text(f'[alpha]\ntoken_secret = "{SENTINEL}"\nnot a valid line\n', encoding="utf-8")
    monkeypatch.setenv("MODAL_TOKENS", "not json")

    assert load_profiles_config() == {}
    assert parse_modal_tokens_data("not json") == {}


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


def _rejected(argv, listing=()):
    """Runs the CLI where argparse must reject the combination; returns (exit code, stderr, terminate mock)."""
    err = io.StringIO()
    with patch("sys.argv", ["manage_sandboxes.py", *argv]), \
            patch("scripts.manage_sandboxes.get_sandboxes", return_value=list(listing)), \
            patch("scripts.manage_sandboxes.terminate_sandboxes") as term, \
            redirect_stderr(err):
        with pytest.raises(SystemExit) as raised:
            manage_main()
    return raised.value.code, err.getvalue(), term


def test_list_with_terminate_is_rejected_by_name_and_terminates_nothing():
    code, err, term = _rejected(["--list", "--terminate", "sb-listed"], listing=[_row("sb-listed")])

    assert code != 0
    assert "--list" in err and "--terminate" in err
    term.assert_not_called()


def test_list_with_keep_is_rejected_by_name_and_terminates_nothing():
    code, err, term = _rejected(["--list", "--keep", "sb-listed"], listing=[_row("sb-listed")])

    assert code != 0
    assert "--list" in err and "--keep" in err
    term.assert_not_called()


def test_terminate_with_keep_is_rejected_so_no_unnamed_sandbox_is_terminated():
    code, err, term = _rejected(
        ["--terminate", "sb-a", "--keep", "sb-b"],
        listing=[_row("sb-a"), _row("sb-b"), _row("sb-c")],
    )

    assert code != 0
    assert "--terminate" in err and "--keep" in err
    term.assert_not_called()


def test_a_failed_termination_exits_1_and_names_the_target():
    code, _, err, term = _run(
        ["--terminate", "sb-listed"],
        listing=[_row("sb-listed")],
        terminated=[{"id": "sb-listed", "status": "error", "error": "Modal rejected the request"}],
    )

    assert code == 1
    assert "sb-listed" in err and "Modal rejected the request" in err
    term.assert_called_once()


def test_json_failed_termination_exits_1_keeps_the_result_and_names_the_target_on_stderr():
    code, out, err, _ = _run(
        ["--json", "--terminate", "sb-listed"],
        listing=[_row("sb-listed")],
        terminated=[{"id": "sb-listed", "status": "error", "error": "Modal rejected the request"}],
    )

    assert code == 1
    assert json.loads(out)["terminated"][0]["status"] == "error"
    assert "sb-listed" in err


def test_one_failed_termination_among_several_exits_1_and_names_only_the_failed_target():
    code, _, err, _ = _run(
        ["--terminate", "sb-good", "sb-bad"],
        listing=[_row("sb-good"), _row("sb-bad")],
        terminated=[{"id": "sb-good", "status": "terminated"}, {"id": "sb-bad", "status": "error", "error": "boom"}],
    )

    assert code == 1
    assert "sb-bad" in err
    assert "sb-good" not in err


def test_terminate_with_an_unreadable_profile_list_fails_by_name_and_checks_no_handle(monkeypatch):
    monkeypatch.delenv("MODAL_PROFILE", raising=False)
    unreadable = RuntimeError("profiles file unreadable")
    with patch("sandbox.profiles._stored_profiles", return_value=None), \
            patch("sandbox.profiles.load_profiles_config", side_effect=unreadable), \
            patch("sandbox._sandbox_lookup.load_profiles_config", side_effect=unreadable), \
            patch("modal.Sandbox.from_id") as from_id:
        result = terminate_sandbox("sb-listed")

    assert result["status"] == "error"
    assert "profiles file unreadable" in result["error"]
    assert "absence is not proven" in result["error"]
    from_id.assert_not_called()


@pytest.fixture
def alpha_active_with_beta_configured():
    """alpha is the active profile and beta is configured, so a default selection leaves beta out."""
    with patch("sandbox._profile_listing.get_active_profile_name", return_value="alpha"), \
            patch("sandbox._profile_listing.load_profiles_config", return_value={"alpha": {}, "beta": {}}):
        yield


@pytest.mark.parametrize(("argv", "listing", "terminated", "keys"), [
    (["--json", "--terminate", "sb-missing"], [], [], {"action", "unresolved", "message"}),
    (
        ["--json", "--terminate", "sb-stopped"],
        [_row("sb-stopped", running=False)],
        [],
        {"action", "message", "running"},
    ),
    (
        ["--json", "--terminate", "sb-listed"],
        [_row("sb-listed")],
        [{"id": "sb-listed", "status": "terminated"}],
        {"action", "dry_run", "terminated", "kept"},
    ),
])
def test_json_terminate_paths_add_one_profile_scope_key_and_keep_their_own_keys(
    argv, listing, terminated, keys, alpha_active_with_beta_configured
):
    _, out, _, _ = _run(argv, listing=listing, terminated=terminated)
    report = json.loads(out)

    assert set(report) == {*keys, "profile_scope"}
    assert report["profile_scope"] == {"queried": "alpha", "not_queried": ["beta"]}


@pytest.mark.parametrize(("argv", "listing", "terminated"), [
    (["--terminate", "sb-listed"], [_row("sb-listed")], [{"id": "sb-listed", "status": "terminated"}]),
    (["--keep", "sb-missing"], [_row("sb-listed")], []),
    (["--terminate", "sb-missing"], [_row("sb-listed")], []),
])
def test_text_terminate_keep_and_refusal_name_the_profiles_queried_and_left_out(
    argv, listing, terminated, alpha_active_with_beta_configured
):
    _, out, err, _ = _run(argv, listing=listing, terminated=terminated)
    text = out + err

    assert PROFILES_LINE in text.splitlines()
