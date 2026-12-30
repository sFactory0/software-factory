"""SOFTWARE_FACTORY_* static provenance follows ADR 0059 and does not depend on startup order (ADR 0190)."""

from __future__ import annotations

import shlex

import pytest

from startup_session_support import (
    interactive_bash_env, pam_bash_env, pam_environment, run_startup, startup,
)

pytestmark = pytest.mark.slow_sandbox

C1 = "1" * 40
C2 = "2" * 40


def _assert_source_line_first(fake) -> None:
    session_env = fake.etc / "factory" / "session-env.sh"
    source_line = f". {shlex.quote(str(session_env))}"
    lines = (fake.root / ".bashrc").read_text(encoding="utf-8").splitlines()
    assert lines[0] == source_line
    assert lines.count(source_line) == 1


def _assert_provenance(fake, *, expected: dict[str, str] | None) -> None:
    environment = pam_environment(fake.etc / "environment")
    bash_env = pam_bash_env(fake)
    login_env = interactive_bash_env(fake)
    bashrc = (fake.root / ".bashrc").read_text(encoding="utf-8")
    env_text = (fake.etc / "environment").read_text(encoding="utf-8")
    if expected is None:
        for values in (environment, bash_env, login_env):
            assert not any(name.startswith("SOFTWARE_FACTORY_") for name in values)
        assert "SOFTWARE_FACTORY_" not in bashrc
        assert "SOFTWARE_FACTORY_" not in env_text
        return
    for values in (environment, bash_env, login_env):
        for name, value in expected.items():
            assert values[name] == value
    for name, value in expected.items():
        assert f'export {name}="{value}"' in bashrc
        assert f'{name}="{value}"' in env_text


def test_software_factory_workspace_keeps_static_provenance_absent_across_reruns(tmp_path):
    fake, _ = startup(
        tmp_path,
        SOFTWARE_FACTORY_COMMIT=C1,
        SOFTWARE_FACTORY_COMMIT_SHORT=C1[:7],
        SOFTWARE_FACTORY_REF="main",
        SOFTWARE_FACTORY_DIRTY="0",
    )
    _assert_provenance(fake, expected=None)
    _assert_source_line_first(fake)
    run_startup(
        fake,
        SOFTWARE_FACTORY_COMMIT=C2,
        SOFTWARE_FACTORY_COMMIT_SHORT=C2[:7],
        SOFTWARE_FACTORY_REF="release",
        SOFTWARE_FACTORY_DIRTY="1",
    )
    _assert_provenance(fake, expected=None)
    _assert_source_line_first(fake)


def test_non_factory_workspace_writes_current_provenance_consistently_across_reruns(tmp_path):
    fake, _ = startup(
        tmp_path,
        workspace="my-app",
        SOFTWARE_FACTORY_COMMIT=C1,
        SOFTWARE_FACTORY_COMMIT_SHORT=C1[:7],
        SOFTWARE_FACTORY_REF="main",
        SOFTWARE_FACTORY_DIRTY="0",
    )
    first = {
        "SOFTWARE_FACTORY_COMMIT": C1,
        "SOFTWARE_FACTORY_COMMIT_SHORT": C1[:7],
        "SOFTWARE_FACTORY_REF": "main",
        "SOFTWARE_FACTORY_DIRTY": "0",
    }
    _assert_provenance(fake, expected=first)
    _assert_source_line_first(fake)

    run_startup(
        fake,
        SOFTWARE_FACTORY_COMMIT=C2,
        SOFTWARE_FACTORY_COMMIT_SHORT=C2[:7],
        SOFTWARE_FACTORY_REF="release",
        SOFTWARE_FACTORY_DIRTY="1",
    )
    second = {
        "SOFTWARE_FACTORY_COMMIT": C2,
        "SOFTWARE_FACTORY_COMMIT_SHORT": C2[:7],
        "SOFTWARE_FACTORY_REF": "release",
        "SOFTWARE_FACTORY_DIRTY": "1",
    }
    _assert_provenance(fake, expected=second)
    _assert_source_line_first(fake)
    assert C1 not in (fake.root / ".bashrc").read_text(encoding="utf-8")
    assert C1 not in (fake.etc / "environment").read_text(encoding="utf-8")
