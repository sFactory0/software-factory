"""The Provider Registry facts the Sign-in store depends on: sharing mode and blob names, declared once per Provider."""

import pytest

from sandbox.providers import host_signin_files, sharing_of, sign_in_blob_names
from sandbox.providers._registry import Provider, validate
from sandbox.sign_ins import CONSUMER_KINDS, SHARING


@pytest.mark.parametrize("provider, sharing", [
    ("codex", "exclusive"),
    ("claude", "exclusive"),
    ("antigravity", "shared"),
    ("opencode", "shared"),
])
def test_each_provider_declares_its_sharing_mode(provider, sharing):
    assert sharing_of(provider) == sharing


@pytest.mark.parametrize("provider, blobs", [
    ("codex", ("auth.json",)),
    ("claude", (".credentials.json", ".claude.json")),
    ("antigravity", ("credentials.json",)),
    ("opencode", ("key",)),
])
def test_each_provider_declares_its_sign_in_blob_names(provider, blobs):
    assert sign_in_blob_names(provider) == blobs


def test_existing_host_sign_in_files_are_unchanged_for_codex_and_claude():
    assert host_signin_files() == {
        "codex": {"auth.json"},
        "claude": {".credentials.json", ".claude.json"},
    }


def test_new_rows_default_to_exclusive_with_no_blobs():
    row = Provider(id="sample", title="Sample")
    assert row.sharing == "exclusive"
    assert row.sign_in_files == ()


def test_a_row_with_an_unknown_sharing_mode_or_repeated_blob_is_refused():
    with pytest.raises(ValueError, match="unknown sharing mode"):
        validate((Provider(id="sample", title="Sample", sharing="pooled"),))
    with pytest.raises(ValueError, match="repeated sign-in file"):
        validate((Provider(id="sample", title="Sample", sign_in_files=("key", "key")),))


def test_the_store_exports_its_sharing_modes_and_consumer_kinds():
    assert SHARING == ("exclusive", "shared")
    assert set(CONSUMER_KINDS) == {
        "modal_sandbox", "openshell_sandbox", "docker_sandbox", "automation_run", "quota_refresher", "host_refresh",
        "writing_model",
    }
