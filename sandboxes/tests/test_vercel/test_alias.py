"""The Preview alias command and its recorded outcome (ADR 0203; issue #765)."""

from __future__ import annotations

import subprocess

import pytest

from sandbox.vercel._alias import AliasResult, preview_alias, set_preview_alias
from sandbox.vercel._service import VercelError

TOKEN = "vercel-secret-token"
DEPLOYMENT = "dpl-preview-1.vercel.app"
BASE = "apps.example.test"
ALIAS = "preview.apps.example.test"


class AliasRunner:
    """A scripted `vercel alias set` process that records argv and the child environment."""

    def __init__(self, *, returncode: int = 0, stdout: str = "", stderr: str = "", timeout: bool = False):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr
        self.timeout = timeout
        self.calls: list[dict] = []

    def __call__(self, command, **options):
        self.calls.append({"command": list(command), **options})
        if self.timeout:
            raise subprocess.TimeoutExpired(command, options["timeout"])
        return subprocess.CompletedProcess(command, self.returncode, stdout=self.stdout, stderr=self.stderr)


@pytest.fixture(autouse=True)
def explicit_cli(monkeypatch):
    monkeypatch.setenv("VERCEL_CLI", "vercel")


def test_preview_alias_names_the_preview_label_under_the_normalized_base_domain():
    assert preview_alias("Apps.Example.Test.") == ALIAS


@pytest.mark.parametrize("base", ["", "https://apps.example.test", "apps.example.test/path", "localhost"])
def test_preview_alias_refuses_a_value_that_is_not_a_bare_domain(base):
    with pytest.raises(VercelError) as error:
        preview_alias(base)
    assert error.value.status == 400


def test_alias_set_runs_the_documented_command_with_the_token_only_in_the_environment():
    runner = AliasRunner()

    result = set_preview_alias(DEPLOYMENT, BASE, TOKEN, runner=runner, environment={"HOME": "/home/factory"})

    call = runner.calls[0]
    assert call["command"] == ["vercel", "alias", "set", DEPLOYMENT, ALIAS]
    assert all(TOKEN not in argument for argument in call["command"])
    assert call["env"]["VERCEL_TOKEN"] == TOKEN
    assert call["env"]["HOME"] == "/home/factory"
    assert call["check"] is False
    assert result == AliasResult(alias=ALIAS, deployment=DEPLOYMENT, state="aliased")


def test_alias_set_adds_the_team_scope_when_one_is_given():
    runner = AliasRunner()

    set_preview_alias(DEPLOYMENT, BASE, TOKEN, scope="team-1", runner=runner, environment={})

    assert runner.calls[0]["command"][-2:] == ["--scope", "team-1"]


def test_alias_set_normalizes_a_deployment_url_with_a_scheme_and_trailing_slash():
    runner = AliasRunner()

    result = set_preview_alias(f"https://{DEPLOYMENT}/", BASE, TOKEN, runner=runner, environment={})

    assert runner.calls[0]["command"][3] == DEPLOYMENT
    assert result.deployment == DEPLOYMENT


@pytest.mark.parametrize("deployment", ["dpl-1.vercel.app/extra", "not a host", ""])
def test_alias_set_refuses_a_deployment_that_is_not_a_bare_host_before_running_the_cli(deployment):
    runner = AliasRunner()

    with pytest.raises(VercelError) as error:
        set_preview_alias(deployment, BASE, TOKEN, runner=runner, environment={})

    assert error.value.status == 400
    assert runner.calls == []


def test_a_rejected_alias_is_recorded_as_failed_with_the_token_redacted():
    runner = AliasRunner(returncode=1, stderr=f"Error: token {TOKEN} cannot alias {ALIAS}\n")

    result = set_preview_alias(DEPLOYMENT, BASE, TOKEN, runner=runner, environment={})

    assert result.state == "failed"
    assert "<redacted>" in (result.detail or "")
    assert TOKEN not in (result.detail or "")
    assert result.as_record() == {
        "alias": ALIAS,
        "deployment": DEPLOYMENT,
        "state": "failed",
        "detail": result.detail,
    }


def test_a_failure_without_output_still_records_a_detail():
    runner = AliasRunner(returncode=1)

    result = set_preview_alias(DEPLOYMENT, BASE, TOKEN, runner=runner, environment={})

    assert result.state == "failed"
    assert result.detail == "The Vercel CLI exited without a message."


def test_a_timed_out_alias_is_recorded_as_uncertain_not_failed():
    runner = AliasRunner(timeout=True)

    result = set_preview_alias(DEPLOYMENT, BASE, TOKEN, runner=runner, environment={})

    assert result.state == "uncertain"
    assert TOKEN not in (result.detail or "")
    assert "check the alias on Vercel" in (result.detail or "")
