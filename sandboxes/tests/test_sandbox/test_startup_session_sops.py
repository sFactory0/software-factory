"""SOPS/Age retention stays with 10-sops.sh; the staging key never enters session files (ADR 0190, ADR 0161)."""

from __future__ import annotations

from pathlib import Path
import re

import pytest

from startup_support import prepare_startup_fake_root
from startup_session_support import (
    interactive_bash_env, pam_environment, run_startup, session_env_vars,
)

pytestmark = pytest.mark.slow_sandbox

STAGING_KEY = "AGE-SECRET-KEY-STAGING-SENTINEL"
DEFAULT_KEY = "AGE-SECRET-KEY-DEFAULT-SENTINEL"


def _workspace(tmp_path: Path):
    fake = prepare_startup_fake_root(tmp_path)
    (fake.etc / "profile.d").mkdir()
    (fake.root / "software-factory" / ".git").mkdir(parents=True)
    return fake


def _assert_staging_not_persisted(fake, staging_value: str) -> None:
    session_env = fake.etc / "factory" / "session-env.sh"
    environment = fake.etc / "environment"
    for path in (
        session_env,
        environment,
        fake.root / ".bashrc",
        fake.etc / "profile.d" / "sops.sh",
    ):
        if path.exists():
            assert staging_value not in path.read_text(encoding="utf-8"), path
    assert not re.search(
        r"(?m)^\s*(?:export\s+)?STAGING_AGE_PRIVATE_KEY=", environment.read_text(encoding="utf-8")
    )
    assert "STAGING_AGE_PRIVATE_KEY" in session_env.read_text(encoding="utf-8")
    shell_env = session_env_vars(session_env, fake.root, {"STAGING_AGE_PRIVATE_KEY": staging_value})
    assert "STAGING_AGE_PRIVATE_KEY" not in shell_env


def test_enable_sops_zero_does_not_persist_staging_or_age_keys_and_purges(tmp_path):
    fake = _workspace(tmp_path)
    sops_dir = fake.root / ".config" / "sops" / "age"
    sops_dir.mkdir(parents=True)
    (sops_dir / "keys.txt").write_text(DEFAULT_KEY + "\n", encoding="utf-8")
    environment = fake.etc / "environment"
    environment.write_text(f"STAGING_AGE_PRIVATE_KEY='{STAGING_KEY}'\n", encoding="utf-8")
    run_startup(
        fake,
        ENABLE_SOPS="0",
        AGE_PRIVATE_KEY=DEFAULT_KEY,
        STAGING_AGE_PRIVATE_KEY=STAGING_KEY,
    )
    session_env = fake.etc / "factory" / "session-env.sh"
    session_text = session_env.read_text(encoding="utf-8")
    environment_text = environment.read_text(encoding="utf-8")
    assert not sops_dir.parent.exists(), "the credentials stage must still purge temporary SOPS state"
    assert "unset AGE_PRIVATE_KEY" in (fake.root / ".bashrc").read_text(encoding="utf-8")
    assert not re.search(
        r"(?m)^\s*(?:export\s+)?(?:AGE_PRIVATE_KEY|SOPS_AGE_KEY|SOPS_AGE_KEY_FILE)=", session_text
    )
    assert "SOPS_AGE_KEY" not in session_text and not re.search(
        r"(?m)^\s*(?:export\s+)?AGE_PRIVATE_KEY=", environment_text
    )
    _assert_staging_not_persisted(fake, STAGING_KEY)


def test_enable_sops_one_retains_the_default_key_without_persisting_the_staging_key(tmp_path):
    fake = _workspace(tmp_path)
    keys_file = fake.root / ".config" / "sops" / "age" / "keys.txt"
    keys_file.parent.mkdir(parents=True)
    keys_file.write_text(DEFAULT_KEY + "\n", encoding="utf-8")
    run_startup(
        fake,
        ENABLE_SOPS="1",
        AGE_PRIVATE_KEY=DEFAULT_KEY,
        STAGING_AGE_PRIVATE_KEY=STAGING_KEY,
    )
    session_env = fake.etc / "factory" / "session-env.sh"
    environment = fake.etc / "environment"
    profile_script = fake.etc / "profile.d" / "sops.sh"
    bashrc = fake.root / ".bashrc"
    retained = pam_environment(environment)
    assert retained["SOPS_AGE_KEY_FILE"] == str(keys_file)
    assert retained["SOPS_AGE_KEY"] == DEFAULT_KEY
    assert retained["AGE_PRIVATE_KEY"] == DEFAULT_KEY
    assert keys_file.read_text(encoding="utf-8").splitlines() == [DEFAULT_KEY, STAGING_KEY]
    assert f'export SOPS_AGE_KEY="{DEFAULT_KEY}"' in bashrc.read_text(encoding="utf-8")
    assert f'export SOPS_AGE_KEY="{DEFAULT_KEY}"' in profile_script.read_text(encoding="utf-8")
    _assert_staging_not_persisted(fake, STAGING_KEY)
    assert "SOPS_AGE_KEY" not in session_env.read_text(encoding="utf-8")
    shell_env = session_env_vars(session_env, fake.root, {"SOPS_AGE_KEY": DEFAULT_KEY, "AGE_PRIVATE_KEY": DEFAULT_KEY})
    assert shell_env["SOPS_AGE_KEY"] == DEFAULT_KEY
    assert shell_env["AGE_PRIVATE_KEY"] == DEFAULT_KEY
    login = interactive_bash_env(fake)
    assert login["SOPS_AGE_KEY"] == DEFAULT_KEY
