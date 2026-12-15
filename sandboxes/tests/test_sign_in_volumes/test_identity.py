"""The identity a saved login names, read locally, matches the one the login flows publish."""

import pytest

from sandbox.sign_in_volumes._identity import identity_from_files
from sign_in_volumes_support import synthetic_files


def test_codex_identity_is_the_id_token_email():
    assert identity_from_files("codex", synthetic_files("codex", "pat@example.test")) == "pat@example.test"


def test_claude_identity_is_the_oauth_account_email():
    assert identity_from_files("claude", synthetic_files("claude", "pat@example.test")) == "pat@example.test"


@pytest.mark.parametrize("files", [
    {"auth.json": b"not json"},
    {"auth.json": b'{"tokens":{"id_token":"no.dots"}}'},
    {"auth.json": b'{"tokens":{"id_token":"a.b.c"}}'},
    {"auth.json": b'{"tokens":{}}'},
])
def test_codex_without_an_email_has_no_identity(files):
    assert identity_from_files("codex", files) is None


def test_claude_without_an_account_has_no_identity():
    assert identity_from_files("claude", {".claude.json": b'{"oauthAccount":{}}', ".credentials.json": b"{}"}) is None


def test_other_providers_have_no_file_identity():
    assert identity_from_files("opencode", {"key": b"synthetic"}) is None
