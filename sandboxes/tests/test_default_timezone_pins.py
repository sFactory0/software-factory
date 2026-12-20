"""Characterization of the factory default timezone (ADR 0148 decision 2).

The factory default (settings, sandbox launch) was written as the same literal in several modules.
These tests pin today's value and behavior so naming the constant cannot change it.
"""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest
from pydantic import ValidationError

from sandbox import config
from sandbox.config import resolve_timezone
from sandbox.quotas._policy import NoPingPeriod
from shared.image import LOCAL_STARTUP_SCRIPT

BASH = shutil.which("bash")
TIMEZONES_JSON = Path(__file__).resolve().parents[2] / "dashboard/packages/types/src/timezones.json"
_PROCESS_SETS_A_ZONE = bool(os.environ.get("TZ") or os.environ.get("DEFAULT_TIMEZONE"))


@pytest.mark.skipif(_PROCESS_SETS_A_ZONE, reason="this process sets TZ or DEFAULT_TIMEZONE, so the fallback is not the default")
def test_with_nothing_set_the_factory_default_timezone_is_asia_kolkata():
    assert resolve_timezone(env={}) == "Asia/Kolkata"


@patch.dict(os.environ, {"TZ": "", "DEFAULT_TIMEZONE": ""})
def test_the_fallback_is_the_module_default_when_the_environment_names_no_zone():
    assert resolve_timezone(env={}) == config.DEFAULT_TIMEZONE


def test_default_timezone_wins_over_tz_and_the_fallback_applies_last():
    assert resolve_timezone(env={"DEFAULT_TIMEZONE": "America/New_York"}) == "America/New_York"
    assert resolve_timezone(env={"TZ": "Europe/London"}) == "Europe/London"
    assert resolve_timezone(env={"DEFAULT_TIMEZONE": "Asia/Tokyo", "TZ": "UTC"}) == "Asia/Tokyo"


def test_the_quota_no_ping_period_defaults_to_asia_kolkata():
    assert NoPingPeriod().timezone == "Asia/Kolkata"
    assert NoPingPeriod().model_dump()["timezone"] == "Asia/Kolkata"


def test_the_factory_default_timezone_is_named_once_and_the_quota_default_follows_it():
    assert config.FACTORY_DEFAULT_TIMEZONE == "Asia/Kolkata"
    assert NoPingPeriod.model_fields["timezone"].default == config.FACTORY_DEFAULT_TIMEZONE
    with pytest.raises(ValidationError, match=f"for example {re.escape(config.FACTORY_DEFAULT_TIMEZONE)} or UTC"):
        NoPingPeriod(timezone="Mars/Olympus")


def _startup_target_tz_expression() -> tuple[str, str]:
    assignments = [
        line.strip()
        for line in LOCAL_STARTUP_SCRIPT.read_text(encoding="utf-8").splitlines()
        if line.lstrip().startswith("TARGET_TZ=")
    ]
    assert len(assignments) == 1, f"expected a single TARGET_TZ assignment in startup.sh, got {assignments!r}"
    expression = assignments[0]
    match = re.fullmatch(r'TARGET_TZ="\$\{TZ:-\$\{DEFAULT_TIMEZONE:-([^}]+)\}\}"', expression)
    assert match, f"unexpected TARGET_TZ expression in startup.sh: {expression!r}"
    return expression, match.group(1)


def test_startup_script_timezone_fallback_agrees_with_factory_default():
    _, fallback = _startup_target_tz_expression()
    assert fallback == config.FACTORY_DEFAULT_TIMEZONE


@pytest.mark.skipif(BASH is None, reason="bash is not installed, so startup.sh timezone expansion cannot be run")
@pytest.mark.parametrize(
    ("env_overrides", "expected"),
    [
        ({}, config.FACTORY_DEFAULT_TIMEZONE),
        ({"TZ": "", "DEFAULT_TIMEZONE": ""}, config.FACTORY_DEFAULT_TIMEZONE),
        ({"DEFAULT_TIMEZONE": "America/New_York"}, "America/New_York"),
        ({"DEFAULT_TIMEZONE": "America/New_York", "TZ": "Europe/London"}, "Europe/London"),
    ],
)
def test_startup_script_timezone_expression_resolves_tz_then_default_timezone_then_fallback(env_overrides, expected):
    expression, _ = _startup_target_tz_expression()
    result = subprocess.run(
        [BASH, "-c", f'set -euo pipefail\n{expression}\nprintf "%s" "$TARGET_TZ"'],
        env={"PATH": str(Path(BASH).parent), **env_overrides},
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout == expected


def test_dashboard_timezones_json_agrees_with_backend_constants():
    expected = {"factory_default_timezone": config.FACTORY_DEFAULT_TIMEZONE}
    raw = TIMEZONES_JSON.read_text(encoding="utf-8")
    assert json.loads(raw) == expected
    assert raw == json.dumps(expected, indent=2) + "\n"
