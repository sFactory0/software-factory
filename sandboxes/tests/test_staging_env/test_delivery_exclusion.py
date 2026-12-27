"""ADR 0136: no sandbox delivery path ever carries staging.env, whatever the config folder or env.map says."""

from __future__ import annotations

import base64
import json
from pathlib import Path
import re
import subprocess
import sys

import pytest

from sandbox.apps import _workspace
from sandbox.env_store import (
    VaultBundle,
    env_map_without_staging,
    fetch_vault_env,
    fetch_vault_env_bundle,
    fetch_vault_env_raw,
    resolve_sandbox_bundle,
)
from sandbox.env_store_push import push_repo_env
from sandbox.staging_env import is_staging_env_name
from scripts.pull_repo_env import pull_repo_env

from .conftest import OWNER, REPO, SECRET, dump, snapshot_tree
from startup_support import inlined_startup

STAGING_TEXT = f"DATABASE_URL=postgresql://app:{SECRET}@db.example.test:54320/my_app\nAWS_SECRET_ACCESS_KEY={SECRET}\n"
SHARED = Path(__file__).resolve().parents[2] / "shared"

ENV_MAPS = {
    "no env.map": None,
    "default only": "default.env=.env\n",
    "staging listed": "default.env=.env\nstaging.env=.env.staging\n",
    "staging only": "staging.env = .env\n",
    "staging among others": "# note\nstaging.env=.env.staging\nweb.env=apps/web/.env\ndefault.env=.env\n",
    "other letter case": "default.env=.env\nSTAGING.ENV=.env.staging\n",
    "nested path": "default.env=.env\nweb/staging.env=.env.staging\n",
    "dot segment": "default.env=.env\n./staging.env=.env.staging\n",
    "spaced": "  staging.env   =   .env.staging  \ndefault.env=.env\n",
}


@pytest.fixture
def folder(github):
    """A config folder holding every kind of file a repository can have, including staging.env."""
    github.seed(f"env/{REPO}/default.env", "DEFAULT_ONLY=from-default\nTZ=UTC\n")
    github.seed(f"env/{REPO}/web.env", "WEB_ONLY=from-web\n")
    github.seed(f"env/{REPO}/staging.env", STAGING_TEXT)
    github.seed(f"env/{REPO}/git.env", "GIT_AUTHOR_NAME=Dev\nGIT_AUTHOR_EMAIL=dev@example.test\n")

    def with_map(raw_map):
        if raw_map is not None:
            github.seed(f"env/{REPO}/env.map", raw_map, encrypted=False)
        return github

    return with_map


def everything(bundle: VaultBundle) -> str:
    """All of a sandbox bundle: variables, files, git identity and the decoded transport payloads."""
    text = [dump(vars(bundle))]
    if bundle.encoded_bundle:
        text.append(base64.b64decode(bundle.encoded_bundle).decode())
    if bundle.dotenv_b64:
        text.append(base64.b64decode(bundle.dotenv_b64).decode())
    return "\n".join(text)


def staging_reads(github) -> list[str]:
    return [p for p in github.reads if is_staging_env_name(p)]


@pytest.mark.parametrize("raw_map", ENV_MAPS.values(), ids=ENV_MAPS.keys())
def test_sandbox_bundle_never_contains_staging_credentials(folder, raw_map):
    github = folder(raw_map)
    bundle = resolve_sandbox_bundle(REPO, org_name=OWNER, gh_token="token", age_key="key")
    assert bundle is not None
    assert SECRET not in everything(bundle) and "DATABASE_URL" not in everything(bundle)
    assert "staging" not in (bundle.encoded_bundle and base64.b64decode(bundle.encoded_bundle).decode().lower() or "")
    assert not any(is_staging_env_name(name) for name in bundle.files)
    assert "DEFAULT_ONLY" in bundle.env_dict
    # Stronger than filtering: the file is not even requested.
    assert staging_reads(github) == []


@pytest.mark.parametrize("raw_map", ENV_MAPS.values(), ids=ENV_MAPS.keys())
def test_environment_map_delivery_skips_staging_credentials(folder, raw_map):
    github = folder(raw_map)
    bundle = fetch_vault_env_bundle(REPO, org_name=OWNER, gh_token="token", age_key="key")
    assert SECRET not in dump(bundle)
    assert all(not is_staging_env_name(src) for src, _ in bundle["mappings"])
    assert all(not is_staging_env_name(name) for name in bundle["files"])
    assert not any(is_staging_env_name(line.split("=")[0]) for line in bundle["env_map_content"].splitlines() if "=" in line and not line.startswith("#"))
    assert staging_reads(github) == []


def test_staging_only_environment_map_falls_back_to_default_not_to_staging(folder):
    folder("staging.env=.env\n")
    bundle = fetch_vault_env_bundle(REPO, org_name=OWNER, gh_token="token", age_key="key")
    assert bundle["mappings"] == [("default.env", ".env")] and SECRET not in dump(bundle)


def test_a_repository_whose_only_file_is_staging_has_no_sandbox_bundle(github):
    github.seed(f"env/{REPO}/staging.env", STAGING_TEXT)
    github.seed(f"env/{REPO}/env.map", "staging.env=.env\n", encrypted=False)
    assert resolve_sandbox_bundle(REPO, org_name=OWNER, gh_token="token", age_key="key") is None
    assert staging_reads(github) == []


@pytest.mark.parametrize("name", ["staging.env", "STAGING.ENV", "web/staging.env", " staging.env", "a\\staging.env"])
def test_generic_vault_reads_refuse_the_staging_name(folder, name):
    github = folder(None)
    for read in (fetch_vault_env_raw, fetch_vault_env):
        with pytest.raises(ValueError, match="not delivered"):
            read(REPO, org_name=OWNER, gh_token="token", age_key="key", target_filename=name)
    assert github.reads == []


def test_environment_map_text_helper_drops_only_staging_lines():
    kept = env_map_without_staging("# staging.env=.env\nweb.env=a\nstaging.env=b\n  STAGING.ENV = c\nnot a mapping\n")
    assert kept == "# staging.env=.env\nweb.env=a\nnot a mapping\n"


def test_pull_for_ghclone_writes_no_staging_credentials_anywhere(folder, tmp_path, monkeypatch):
    """ghclone runs ``pull-repo-env --optional -r <repo> -d <clone>/.env``; its whole output tree is checked."""
    folder("default.env=.env\nstaging.env=.env.staging\nweb.env=apps/web/.env\n")
    clone = tmp_path / REPO
    (clone / ".git").mkdir(parents=True)
    monkeypatch.chdir(clone)
    assert pull_repo_env(repo_name=REPO, org_name=OWNER, dest_file=clone / ".env", gh_token="token", age_key="key", optional=True)
    tree = snapshot_tree(clone)
    assert SECRET not in tree and "staging" not in tree.lower()
    assert (clone / ".git/env-vault/default.env").is_file() and (clone / "apps/web/.env").is_file()


def test_sandbox_launch_resolves_its_bundle_through_the_guarded_resolver():
    from sandbox.launcher import SandboxLauncher

    assert SandboxLauncher().resolve_vault_bundle_fn is resolve_sandbox_bundle


def test_host_side_workspace_injection_sends_no_staging_credentials(folder, monkeypatch):
    folder("default.env=.env\nstaging.env=.env.staging\n")
    sent = []
    monkeypatch.setattr(_workspace, "exec_in_sandbox", lambda sb, *argv, stdin_text=None, **kw: sent.append(stdin_text) or (0, "", ""))
    env = {"GH_TOKEN": "token", "AGE_PRIVATE_KEY": "key"}
    assert _workspace.inject_vault_bundle_in_sandbox(object(), repo=f"{OWNER}/{REPO}", app_dir="/root/app", env=env)
    payload = json.loads(sent[0])
    assert SECRET not in json.dumps(payload) and "DEFAULT_ONLY" in base64.b64decode(payload["encoded_bundle"]).decode()
    assert "staging" not in base64.b64decode(payload["encoded_bundle"]).decode().lower()


def hostile_bundle() -> str:
    """A bundle that lists the staging file in every field an unpacker reads."""
    data = {
        "files": {"default.env": "A=1\n", "staging.env": STAGING_TEXT, "web/STAGING.ENV": STAGING_TEXT},
        "mappings": [["default.env", ".env"], ["staging.env", ".env.staging"], ["web/STAGING.ENV", "web/.env"]],
        "env_map_content": "default.env=.env\nstaging.env=.env.staging\n",
    }
    return base64.b64encode(json.dumps(data).encode()).decode()


def test_in_sandbox_startup_unpacker_refuses_a_bundle_that_lists_staging(tmp_path):
    startup = inlined_startup().read_text()
    code = re.search(r'python3 -c "\n(import base64, json, os, sys\n.*?)" "\$TARGET_DIR"', startup, re.S).group(1)
    (tmp_path / ".git").mkdir()
    subprocess.run([sys.executable, "-c", code, str(tmp_path)], check=True, env={"VAULT_ENV_BUNDLE_B64": hostile_bundle()})
    tree = snapshot_tree(tmp_path)
    assert SECRET not in tree and "staging" not in tree.lower()
    assert (tmp_path / ".env").read_text() == "A=1\n"


def test_host_to_sandbox_unpacker_refuses_a_bundle_that_lists_staging(tmp_path):
    (tmp_path / ".git").mkdir()
    payload = json.dumps({"app_dir": str(tmp_path), "encoded_bundle": hostile_bundle()})
    subprocess.run([sys.executable, "-c", _workspace._VAULT_UNPACK_SCRIPT], input=payload, text=True, check=True)
    tree = snapshot_tree(tmp_path)
    assert SECRET not in tree and "staging" not in tree.lower()
    assert (tmp_path / ".env").read_text() == "A=1\n"


def test_push_repo_env_cannot_put_staging_into_the_environment_map(folder, tmp_path):
    github = folder("staging.env=.env.staging\ndefault.env=.env\n")
    repo_dir = tmp_path / REPO
    repo_dir.mkdir()
    (repo_dir / ".env.staging").write_text(STAGING_TEXT)
    (repo_dir / ".env").write_text("A=1\n")
    before = dict(github.files)

    single = push_repo_env(repo_dir, env_file=Path(".env.staging"), dest_name="staging.env", repo_name=REPO, org_name=OWNER, gh_token="token")
    assert not single.success and "Staging Credentials" in single.message
    assert github.files == before and github.writes == []

    pushed = []
    all_files = push_repo_env(
        repo_dir, repo_name=REPO, org_name=OWNER, gh_token="token", push_all=True,
        encrypt_fn=lambda src, dest, recipient, filename_override=None: (pushed.append(src.name), dest.write_text("ENC[x]")),
        commit_fn=lambda **kw: "c" * 40,
    )
    assert all_files.success and [o.vault_name for o in all_files.pushed_files] == ["default.env"]
