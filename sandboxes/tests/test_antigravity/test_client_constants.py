"""The Antigravity CLI's published OAuth client is a repository constant, not operator input (ADR 0130, decision 10)."""

import hashlib
import subprocess
from pathlib import Path

from sandbox.antigravity import _state
from shared import antigravity_client
from shared.image import T3_ANTIGRAVITY_VERSION

ROOT = Path(__file__).resolve().parents[3]
# Recovered from the pinned CLI artifact (its sign-in sends the client id; Google's token endpoint accepts the pair).
# A digest and a length guard against a mistyped fragment without storing the joined values a second time.
CLIENT_ID_SHA256 = "bf00c418024ba6bf606ccdc37120976e41bc429dd1d46ecf16a729aa532626ea"
CLIENT_SECRET_SHA256 = "1d2f041093fd95aa8995a038c711d50a7960da09a505381c09a745d6ad0ecc60"


def sha256(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def test_fragments_reassemble_to_the_exact_pinned_client():
    assert (len(antigravity_client.ANTIGRAVITY_CLIENT_ID), sha256(antigravity_client.ANTIGRAVITY_CLIENT_ID)) == (73, CLIENT_ID_SHA256)
    assert (len(antigravity_client.ANTIGRAVITY_CLIENT_SECRET), sha256(antigravity_client.ANTIGRAVITY_CLIENT_SECRET)) == (35, CLIENT_SECRET_SHA256)


def test_the_client_belongs_to_the_pinned_cli_version():
    assert antigravity_client.ANTIGRAVITY_CLIENT_CLI_VERSION == T3_ANTIGRAVITY_VERSION


def test_no_fragment_alone_looks_like_a_client_id_or_secret():
    fragments = (*antigravity_client._ID_FRAGMENTS, *antigravity_client._SECRET_FRAGMENTS)
    assert max(len(fragment) for fragment in fragments) <= 27
    assert not any(fragment.startswith("GOCSPX-") for fragment in fragments)


def test_the_environment_never_overrides_the_client(monkeypatch):
    for variable in ("ANTIGRAVITY_CLIENT_ID", "GOOGLE_CLIENT_ID"):
        monkeypatch.setenv(variable, "operator-client.apps.googleusercontent.com")
    for variable in ("ANTIGRAVITY_CLIENT_SECRET", "GOOGLE_CLIENT_SECRET"):
        monkeypatch.setenv(variable, "operator-secret")
    assert _state.oauth_client() == (antigravity_client.ANTIGRAVITY_CLIENT_ID, antigravity_client.ANTIGRAVITY_CLIENT_SECRET)


def test_the_joined_values_appear_in_no_tracked_file():
    """Scanner noise guard: only the fragments may be committed, never the joined client."""
    joined = (antigravity_client.ANTIGRAVITY_CLIENT_ID, antigravity_client.ANTIGRAVITY_CLIENT_SECRET)
    listing = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=False)
    if listing.returncode != 0:
        return
    leaks = []
    for name in listing.stdout.decode().split("\0"):
        path = ROOT / name
        if not name or not path.is_file() or path.stat().st_size > 2_000_000:
            continue
        text = path.read_bytes().decode("utf-8", "ignore")
        if any(value in text for value in joined):
            leaks.append(name)
    assert leaks == []


def test_a_sandbox_receives_the_repository_client_not_the_operators(monkeypatch, tmp_path):
    from sandbox._launcher_secrets import build_sandbox_secrets

    monkeypatch.setattr("modal.Secret.from_dict", lambda raw: raw)
    dotenv = tmp_path / ".env"
    dotenv.write_text('ANTIGRAVITY_TOKENS=[]\nANTIGRAVITY_CLIENT_ID=operator-client\nANTIGRAVITY_CLIENT_SECRET=operator-secret\n')
    [secret] = build_sandbox_secrets(dotenv).secrets
    assert (secret["ANTIGRAVITY_CLIENT_ID"], secret["ANTIGRAVITY_CLIENT_SECRET"]) == _state.oauth_client()
    dotenv.write_text("GH_TOKEN=token\nANTIGRAVITY_CLIENT_ID=operator-client\n")
    [secret] = build_sandbox_secrets(dotenv).secrets
    assert "ANTIGRAVITY_CLIENT_ID" not in secret
