"""CLI wiring for explicit Vercel dashboard submission recovery."""

from __future__ import annotations

import os
import subprocess
import sys

import pytest

from sandbox import dashboards_vercel_cli as cli

COMMIT = "a" * 40


def test_python_m_runs_main_and_its_exit_status_reaches_the_caller(tmp_path):
    """`python -m` must call main: --recover without --deploy is refused by argument parsing, before any service loads."""
    result = subprocess.run(
        [sys.executable, "-m", "sandbox.dashboards_vercel_cli", "--status", "--recover"],
        cwd=tmp_path, env={"PATH": os.environ.get("PATH", "")}, capture_output=True, text=True,
        timeout=120, check=False,
    )

    assert result.returncode == 2
    assert "--recover requires --deploy." in result.stderr


class FakeDashboards:
    env = {
        "FACTORY_DASHBOARD_VERCEL_PROJECT_ID": "prj-dashboard",
        "FACTORY_DEPLOYER_VERCEL_PROJECT_ID": "prj-deployer",
    }

    def __init__(self):
        self.calls = []

    def deploy(self, commit, *, recover=False):
        self.calls.append(("deploy", commit, recover))
        return {"available": True}

    def refresh(self):
        self.calls.append(("refresh",))
        return {"available": True}

    def status(self):
        self.calls.append(("status",))
        return {"available": True}


def test_cli_deploy_forwards_explicit_recovery(monkeypatch, capsys):
    dashboards = FakeDashboards()
    monkeypatch.setattr(cli, "_services", lambda: dashboards)

    assert cli.main(["--deploy", "--commit", COMMIT, "--recover"]) == 0
    assert cli.main(["--deploy", "--commit", COMMIT]) == 0
    assert dashboards.calls == [("deploy", COMMIT, True), ("deploy", COMMIT, False)]
    assert '"available": true' in capsys.readouterr().out


def test_cli_recover_requires_deploy_before_loading_services(monkeypatch):
    def fail():
        raise AssertionError("services must not load for invalid arguments")

    monkeypatch.setattr(cli, "_services", fail)
    with pytest.raises(SystemExit) as error:
        cli.main(["--status", "--recover"])

    assert error.value.code == 2


MARKER = "e" * 64


class RecordingDashboards(FakeDashboards):
    def deploy(self, commit, **kwargs):
        self.calls.append(("deploy", commit, kwargs))
        return {"available": True}


def test_cli_deploy_of_one_kind_saves_the_marker_it_was_given(monkeypatch, capsys):
    dashboards = RecordingDashboards()
    monkeypatch.setattr(cli, "_services", lambda: dashboards)

    def no_checkout(*_args):
        raise AssertionError("the checkout must not be read when the marker is supplied")

    monkeypatch.setattr(cli, "_input_fingerprints", no_checkout)

    assert cli.main(["--deploy", "--commit", COMMIT, "--kind", "deployer", "--input-fingerprint", MARKER]) == 0

    assert dashboards.calls == [
        ("deploy", COMMIT, {"recover": False, "kinds": ["deployer"], "input_fingerprints": {"deployer": MARKER}}),
    ]
    assert '"available": true' in capsys.readouterr().out


@pytest.mark.parametrize(
    "argv",
    [
        ["--deploy", "--commit", COMMIT, "--kind", "deployer"],
        ["--deploy", "--commit", COMMIT, "--input-fingerprint", MARKER],
        ["--status", "--kind", "deployer", "--input-fingerprint", MARKER],
        ["--deploy", "--commit", COMMIT, "--kind", "other", "--input-fingerprint", MARKER],
    ],
)
def test_cli_kind_and_marker_are_given_together_with_deploy(monkeypatch, argv):
    def fail():
        raise AssertionError("services must not load for invalid arguments")

    monkeypatch.setattr(cli, "_services", fail)
    with pytest.raises(SystemExit) as error:
        cli.main(argv)

    assert error.value.code == 2
