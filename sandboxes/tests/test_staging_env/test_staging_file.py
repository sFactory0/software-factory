"""The staging file itself: reads, conditional writes, merging, and never echoing a value."""

from __future__ import annotations

import pytest

from sandbox.config_store import CentralConfigStore
from sandbox.staging_env import (
    StagingEnvConflict,
    StagingEnvError,
    is_staging_env_name,
    merge_staging_values,
    read_staging_env,
    staging_env_path,
    write_staging_env,
)

from .conftest import OWNER, REPO, SECRET, fake_decrypt

pytestmark = pytest.mark.slow_sandbox


@pytest.fixture
def store(github):
    return CentralConfigStore(OWNER, "token")


@pytest.mark.parametrize("name", ["staging.env", "Staging.Env", "env/x/staging.env", "a\\STAGING.ENV", " staging.env "])
def test_every_spelling_of_the_staging_name_is_recognized(name):
    assert is_staging_env_name(name)


@pytest.mark.parametrize("name", ["default.env", "staging.env.bak", "mystaging.env", ".env.staging", "staging.envx", ""])
def test_other_names_are_not_staging(name):
    assert not is_staging_env_name(name)


@pytest.mark.parametrize("repo", ["../x", "a/b", "", "..", "x y/z"])
def test_repository_names_cannot_escape_the_folder(repo):
    with pytest.raises(ValueError):
        staging_env_path(repo)


def test_missing_file_reads_as_empty_without_a_version(store):
    current = read_staging_env(store, REPO)
    assert current.values == {} and current.sha is None


def test_write_is_create_only_then_conditional(store, github):
    write_staging_env(store, REPO, {"A": "1"}, expected_sha=None)
    assert github.writes[-1][2] is None
    stored = read_staging_env(store, REPO)
    assert stored.values == {"A": "1"}
    write_staging_env(store, REPO, {"A": "2"}, expected_sha=stored.sha)
    assert github.writes[-1][2] == stored.sha
    assert read_staging_env(store, REPO).values == {"A": "2"}


def test_a_competing_creation_is_a_conflict_not_an_overwrite(store, github):
    github.seed(staging_env_path(REPO), "THEIRS=1\n")
    with pytest.raises(StagingEnvConflict):
        write_staging_env(store, REPO, {"MINE": "1"}, expected_sha=None)
    assert github.plaintext(staging_env_path(REPO)) == "THEIRS=1\n"


def test_a_stale_version_is_a_conflict_not_an_overwrite(store, github):
    github.seed(staging_env_path(REPO), "A=1\n")
    stale = read_staging_env(store, REPO).sha
    github.seed(staging_env_path(REPO), "A=changed-by-someone-else\n")
    with pytest.raises(StagingEnvConflict):
        write_staging_env(store, REPO, {"A": "mine"}, expected_sha=stale)
    assert github.plaintext(staging_env_path(REPO)) == "A=changed-by-someone-else\n"


def test_stored_text_is_ciphertext_and_values_are_not_visible(store, github):
    write_staging_env(store, REPO, {"DATABASE_URL": f"postgresql://u:{SECRET}@h/db"}, expected_sha=None)
    assert SECRET not in github.text(staging_env_path(REPO))


@pytest.mark.parametrize("output", [f"DATABASE_URL={SECRET}\n", "ENC[AES256_GCM,data:x]\nDATABASE_URL=" + SECRET + "\n"])
def test_output_that_could_be_plaintext_is_never_written(store, github, output):
    with pytest.raises(StagingEnvError, match="not trusted") as raised:
        write_staging_env(store, REPO, {"DATABASE_URL": SECRET}, expected_sha=None, encrypt=lambda plaintext: output)
    assert SECRET not in str(raised.value) and github.writes == []


def test_encryption_and_decryption_failures_never_echo_values(store, github):
    def explode(_text):
        raise RuntimeError(f"cannot process {SECRET}")

    with pytest.raises(StagingEnvError) as encrypting:
        write_staging_env(store, REPO, {"A": SECRET}, expected_sha=None, encrypt=explode)
    github.seed(staging_env_path(REPO), "A=1\n")
    with pytest.raises(StagingEnvError) as decrypting:
        read_staging_env(store, REPO, decrypt=explode)
    assert SECRET not in str(encrypting.value) + str(decrypting.value)


def test_a_file_that_is_not_sops_output_fails_closed(store, github):
    github.seed(staging_env_path(REPO), f"A={SECRET}\n", encrypted=False)
    with pytest.raises(StagingEnvError) as raised:
        read_staging_env(store, REPO, decrypt=lambda text: fake_decrypt(text))
    assert SECRET not in str(raised.value)


def test_merge_adds_missing_keeps_existing_and_preserves_operator_keys():
    merge = merge_staging_values({"A": "1", "B": "2", "OPERATOR": "x"}, {"A": "1", "B": "new", "C": "3"})
    assert merge.values == {"A": "1", "B": "2", "OPERATOR": "x", "C": "3"}
    assert (merge.added, merge.kept, merge.replaced, merge.changed) == (("C",), ("B",), (), True)


def test_merge_replaces_only_named_keys():
    merge = merge_staging_values({"A": "1", "B": "2"}, {"A": "new", "B": "new"}, overwrite=frozenset({"A"}))
    assert merge.values == {"A": "new", "B": "2"} and merge.replaced == ("A",) and merge.kept == ("B",)


def test_merge_of_identical_values_changes_nothing():
    assert not merge_staging_values({"A": "1"}, {"A": "1"}, overwrite=frozenset({"A"})).changed
