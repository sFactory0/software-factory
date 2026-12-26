"""Regression tests for #760 and #871. A per-ID --check whose profile list cannot be loaded is inconclusive, never a
crash or absence, and a malformed or unreadable profile configuration is named rather than read as "no configured
profiles". A --terminate or --keep target that the listing does not return fails the command, names the target, and
terminates nothing. Their text and --json output name the profile scope they queried and left out (#939).

Modal, the profile loader and the listing are mocked at their seams, so no network call is made. These tests sit beside
test_manage_sandboxes.py because that file is at the 500-line budget (ADR 0027).
"""

import io
import json
import os
import socket
import subprocess
import sys
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import modal
import pytest

from sandbox.lifecycle import probe_sandbox_by_id, terminate_sandbox
from sandbox.profiles import ProfileConfigError, load_profiles_config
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


def test_lenient_loader_raises_for_a_malformed_configuration_without_parser_text(offline_profiles, monkeypatch, caplog):
    config, _, _ = offline_profiles
    config.write_text(f'[alpha]\ntoken_secret = "{SENTINEL}"\nnot a valid line\n', encoding="utf-8")
    monkeypatch.setenv("MODAL_TOKENS", "not json")
    with pytest.raises(ProfileConfigError) as raised:
        load_profiles_config()
    message = str(raised.value) + caplog.text
    assert f"modal config {config.resolve()} could not be read or parsed (TOMLDecodeError at line 3" in message
    assert "MODAL_TOKENS could not be parsed as JSON (JSONDecodeError at line 1, column 1)" in message
    assert "not a valid line" not in message and SENTINEL not in message and "(at line" not in message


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


# Subprocess checks (#871). The Modal SDK reads its configuration at `import modal`, so a malformed file fails the CLI
# before any argument is parsed. Each child gets a controlled environment, and MODAL_SERVER_URL names a local listener:
# a connection to it would be a Modal call, which a malformed configuration must never make.
_CLI = Path(__file__).resolve().parents[1] / "scripts" / "manage_sandboxes.py"
# A valid configuration reaches the profile probe. Its existence check is poll(), so the stub raises NotFoundError there
# (the pending-work sandbox-existence rule). No request is made.
_STUBBED_CHILD = """
import runpy
import sys
from unittest.mock import MagicMock, patch

import modal

handle = MagicMock()
handle.poll.side_effect = modal.exception.NotFoundError("no such sandbox")
with patch("modal.Client.from_credentials"), patch("modal.Sandbox.from_id", return_value=handle):
    sys.argv = sys.argv[1:]
    runpy.run_path(sys.argv[0], run_name="__main__")
"""
# Control for the no-contact checks: a child that connects to the listener must be reported as contacted.
_CONNECTING_CHILD = (
    "import os, socket; port = int(os.environ['MODAL_SERVER_URL'].rsplit(':', 1)[1]); "
    "socket.create_connection(('127.0.0.1', port)).close()"
)


def _run_child(tmp_path, argv, config, env=None):
    """Runs argv with a controlled environment. Returns (exit code, stdout, stderr, contacted)."""
    with socket.create_server(("127.0.0.1", 0)) as listener:
        listener.setblocking(False)
        child_env = {"PATH": os.environ.get("PATH", ""), "HOME": str(tmp_path), "MODAL_CONFIG_PATH": str(config),
                     "MODAL_SERVER_URL": f"http://127.0.0.1:{listener.getsockname()[1]}", **(env or {})}
        done = subprocess.run(argv, env=child_env, capture_output=True, text=True, timeout=120, check=False)
        try:
            listener.accept()[0].close()
        except BlockingIOError:
            return done.returncode, done.stdout, done.stderr, False
        return done.returncode, done.stdout, done.stderr, True


def _run_check(tmp_path, config, *, env=None, stubbed=False):
    prefix = [sys.executable, "-c", _STUBBED_CHILD] if stubbed else [sys.executable]
    return _run_child(tmp_path, [*prefix, str(_CLI), "--check", "sb-probe-1"], config, env)


def _malformed_config(tmp_path):
    config = tmp_path / "modal.toml"
    config.write_text(
        f'[alpha]\ntoken_id = "ak-alpha"\ntoken_secret = "{SENTINEL}"\nnot a valid line\n', encoding="utf-8"
    )
    return config


def test_check_with_a_malformed_modal_config_prints_inconclusive_json_and_exits_2_without_a_traceback(tmp_path):
    config = _malformed_config(tmp_path)

    code, out, err, contacted = _run_check(tmp_path, config)

    assert code == 2
    assert json.loads(out) == {
        "id": "sb-probe-1",
        "status": "inconclusive",
        "owner_profile": None,
        "creator": None,
        "profiles": [{
            "profile": None,
            "outcome": "inconclusive",
            "error": f"profiles could not be loaded: modal config {config.resolve()} could not be read or parsed "
            "(InvalidError)",
        }],
    }
    assert "Traceback" not in err
    assert not contacted, "a malformed configuration must not reach Modal: no poll() call"


def test_check_with_a_malformed_modal_config_prints_neither_the_parser_text_nor_the_secret(tmp_path):
    code, out, err, _ = _run_check(tmp_path, _malformed_config(tmp_path))

    report = json.loads(out)
    assert code == 2
    assert report["status"] == "inconclusive"
    text = out + err
    assert "Error when reading the modal configuration" not in text
    assert "(at line" not in text
    assert "not a valid line" not in text
    assert SENTINEL not in text


def test_check_with_a_malformed_modal_config_stays_inconclusive_when_modal_tokens_supply_profiles(tmp_path):
    tokens = json.dumps([{"name": "beta", "token_id": "ak-beta", "token_secret": "as-beta"}])

    code, out, _, contacted = _run_check(tmp_path, _malformed_config(tmp_path), env={"MODAL_TOKENS": tokens})

    report = json.loads(out)
    assert code == 2
    assert report["status"] == "inconclusive"
    assert [entry["profile"] for entry in report["profiles"]] == [None]
    assert not contacted


def test_check_with_an_absent_modal_config_still_reports_no_configured_profiles(tmp_path):
    code, out, err, contacted = _run_check(tmp_path, tmp_path / "absent.toml")

    assert code == 2
    assert json.loads(out)["profiles"] == [
        {"profile": None, "outcome": "inconclusive", "error": "no configured profiles"}
    ]
    assert "Traceback" not in err
    assert not contacted


def test_check_with_a_valid_modal_config_probes_the_profile_as_before(tmp_path):
    config = tmp_path / "modal.toml"
    config.write_text('[alpha]\ntoken_id = "ak-alpha"\ntoken_secret = "as-alpha"\n', encoding="utf-8")

    code, out, err, contacted = _run_check(tmp_path, config, stubbed=True)

    assert code == 0
    assert json.loads(out) == {
        "id": "sb-probe-1",
        "status": "absent",
        "owner_profile": None,
        "creator": None,
        "profiles": [{"profile": "alpha", "outcome": "not_found"}],
    }
    assert "Traceback" not in err
    assert not contacted


def test_a_child_that_connects_to_the_listener_is_reported_as_contacted(tmp_path):
    _, _, _, contacted = _run_child(tmp_path, [sys.executable, "-c", _CONNECTING_CHILD], tmp_path / "absent.toml")

    assert contacted
