"""The explicit pull is the only reader besides deploy-app, and deploy-app reads it on top of the default."""

from __future__ import annotations

import os
import stat
import sys

import pytest

from sandbox.app_deploy import _deploy
from scripts import pull_repo_env as pull_module
from scripts.pull_repo_env import pull_repo_env

from .conftest import OWNER, REPO, SECRET, snapshot_tree

STAGING = f"DATABASE_URL=postgresql://app:{SECRET}@db.example.test/my_app\n"


@pytest.fixture
def staged(github):
    github.seed(f"env/{REPO}/default.env", "FROM_DEFAULT=1\nSHARED=default\n")
    github.seed(f"env/{REPO}/staging.env", STAGING)
    return github


def pull(dest, **kw):
    return pull_repo_env(repo_name=REPO, org_name=OWNER, dest_file=dest, gh_token="token", name="staging.env", **kw)


def test_named_pull_writes_exactly_the_destination_with_owner_only_mode(staged, tmp_path, monkeypatch):
    (tmp_path / ".git").mkdir()
    monkeypatch.chdir(tmp_path)
    assert pull(tmp_path / "out" / "staging.env")
    written = tmp_path / "out" / "staging.env"
    assert written.read_text() == STAGING and stat.S_IMODE(written.stat().st_mode) == 0o600
    assert sorted(p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*") if p.is_file()) == ["out/staging.env"]


def test_named_pull_never_writes_the_default_env_cache_or_git_identity(staged, tmp_path, monkeypatch):
    (tmp_path / ".git").mkdir()
    monkeypatch.chdir(tmp_path)
    assert pull(tmp_path / "staging.env")
    assert not (tmp_path / ".env").exists() and not (tmp_path / ".git" / "env-vault").exists()
    assert snapshot_tree(tmp_path / ".git") == ""


def test_named_pull_requires_an_explicit_destination(staged, capsys):
    assert not pull(None)
    assert "--dest" in capsys.readouterr().err


def test_named_pull_keeps_an_existing_file_unless_forced(staged, tmp_path):
    dest = tmp_path / ".env"
    dest.write_text("MINE=1\n")
    assert not pull(dest) and dest.read_text() == "MINE=1\n"
    assert pull(dest, force=True) and dest.read_text() == STAGING


@pytest.mark.parametrize("name", ["env.map", "../default.env", "a/b.env", "", ".."])
def test_named_pull_rejects_names_that_are_not_plain_files(staged, tmp_path, capsys, name):
    assert not pull_repo_env(repo_name=REPO, org_name=OWNER, dest_file=tmp_path / "x", gh_token="t", age_key="k", name=name)
    assert not (tmp_path / "x").exists()


def test_named_pull_of_a_missing_file_reports_it_without_creating_anything(github, tmp_path, capsys):
    assert not pull(tmp_path / "staging.env")
    assert "No 'staging.env'" in capsys.readouterr().err and not (tmp_path / "staging.env").exists()


def test_named_pull_error_does_not_echo_values(staged, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("sandbox.env_store.decrypt_sops_payload", lambda *a, **k: (_ for _ in ()).throw(RuntimeError(SECRET)))
    assert not pull(tmp_path / "staging.env")
    assert SECRET not in capsys.readouterr().err


def test_named_pull_fails_closed_without_staging_key(staged, tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("STAGING_AGE_PRIVATE_KEY", raising=False)
    assert not pull(tmp_path / "staging.env")
    assert "staging_age_private_key" in capsys.readouterr().err


def test_command_line_selects_a_file_by_name(staged, tmp_path, monkeypatch, capsys):
    (tmp_path / ".git").mkdir()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["pull-repo-env", "-r", REPO, "-o", OWNER, "-t", "token", "-k", "wrong-key", "--name", "staging.env", "-d", "mine.env"])
    with pytest.raises(SystemExit) as done:
        pull_module.main()
    assert done.value.code == 0 and (tmp_path / "mine.env").read_text() == STAGING
    assert SECRET not in capsys.readouterr().out


def test_command_line_name_without_dest_exits_nonzero_and_writes_nothing(staged, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["pull-repo-env", "-r", REPO, "-o", OWNER, "-t", "token", "--name", "staging.env"])
    with pytest.raises(SystemExit) as done:
        pull_module.main()
    assert done.value.code == 1 and os.listdir(tmp_path) == []


def test_the_default_pull_is_unchanged_and_still_excludes_staging(staged, tmp_path, monkeypatch):
    (tmp_path / ".git").mkdir()
    monkeypatch.chdir(tmp_path)
    assert pull_repo_env(repo_name=REPO, org_name=OWNER, dest_file=tmp_path / ".env", gh_token="token", age_key="key")
    assert (tmp_path / ".env").read_text() == "FROM_DEFAULT=1\nSHARED=default\n"


def base_env(mode="github", local_dir=None):
    return _deploy._resolve_base_env(mode, local_dir, REPO, OWNER, "token", "")


def test_deploy_reads_staging_on_top_of_the_default_environment(staged):
    staged.seed(f"env/{REPO}/staging.env", STAGING + "SHARED=staging\n")
    env = base_env()
    assert env["FROM_DEFAULT"] == "1" and env["SHARED"] == "staging" and SECRET in env["DATABASE_URL"]


def test_deploy_without_a_staging_file_uses_the_default_environment_only(github):
    github.seed(f"env/{REPO}/default.env", "FROM_DEFAULT=1\n")
    assert base_env() == {"FROM_DEFAULT": "1"}


def test_deploy_with_only_a_staging_file_still_receives_it(github):
    github.seed(f"env/{REPO}/staging.env", STAGING)
    assert SECRET in base_env()["DATABASE_URL"]


def test_deploy_stops_rather_than_run_without_credentials_it_cannot_read(staged, monkeypatch):
    github_text = staged.files[f"env/{REPO}/staging.env"][0].decode()
    monkeypatch.setattr("sandbox.env_store.decrypt_sops_payload", lambda text, **kw: (_ for _ in ()).throw(RuntimeError(SECRET)) if text == github_text else "FROM_DEFAULT=1\n")
    with pytest.raises(RuntimeError, match="Staging Credentials") as raised:
        base_env()
    assert SECRET not in str(raised.value)


def test_deploy_fails_closed_without_staging_key_even_when_default_key_exists(staged, monkeypatch):
    monkeypatch.delenv("STAGING_AGE_PRIVATE_KEY", raising=False)
    monkeypatch.setenv("AGE_PRIVATE_KEY", "not-the-staging-key")
    with pytest.raises(RuntimeError, match="staging_age_private_key.*STAGING_AGE_PRIVATE_KEY"):
        base_env()


def test_local_deploys_never_read_the_config_store_staging_file(staged, tmp_path):
    (tmp_path / ".env").write_text("LOCAL=1\n")
    staged.reads.clear()
    assert base_env("local", tmp_path) == {"LOCAL": "1"} and staged.reads == []
