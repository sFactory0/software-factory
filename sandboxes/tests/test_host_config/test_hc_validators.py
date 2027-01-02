"""Validators reject malformed values with fixed messages and normalize good ones."""

import pytest

from host_config_support import ED25519
from sandbox.host_config import Rejected, mask_hint
from sandbox.host_config import _validators as validators

pytestmark = pytest.mark.slow_sandbox


@pytest.mark.parametrize("value", ["Europe/Berlin", "Asia/Kolkata", "UTC", "America/Argentina/Buenos_Aires", " Asia/Tokyo "])
def test_timezone_accepts_iana_names(value):
    assert validators.timezone(value) == value.strip()


@pytest.mark.parametrize("value", ["", "Mars/Olympus", "Not A Zone", "../etc/passwd", "/etc/localtime", "Europe/", "UTC+25", "Europe\nBerlin"])
def test_timezone_rejects_anything_that_is_not_an_iana_name(value):
    with pytest.raises(Rejected):
        validators.timezone(value)


def test_ssh_public_key_accepts_an_openssh_line_and_keeps_its_comment():
    assert validators.ssh_public_key(f"  {ED25519}\n") == ED25519
    assert validators.ssh_public_key(ED25519.split()[0] + " " + ED25519.split()[1]) == " ".join(ED25519.split()[:2])


@pytest.mark.parametrize("value", [
    "",
    "not a key",
    "ssh-ed25519",
    "ssh-ed25519 !!!notbase64!!!",
    "ssh-rsa " + ED25519.split()[1],  # blob names ed25519, prefix says rsa
    "ssh-dss AAAAB3NzaC1kc3MAAACB",
    "-----BEGIN OPENSSH PRIVATE KEY-----",
    ED25519 + "\nssh-ed25519 AAAA",  # two lines
])
def test_ssh_public_key_rejects_malformed_lines(value):
    with pytest.raises(Rejected):
        validators.ssh_public_key(value)


def test_generated_sandbox_key_pair_validates():
    from sandbox.host_config._sandbox_ssh_key import generate_keypair
    private_key, public_key = generate_keypair()
    assert validators.ssh_public_key(public_key) == public_key
    assert validators.ssh_private_key(private_key) == private_key


@pytest.mark.parametrize("value", ["sandboxes.example.com", "https://sandboxes.example.com", "localhost:3000", "a.b"])
def test_domain_accepts_hosts_and_urls(value):
    assert validators.domain(value) == value


@pytest.mark.parametrize("value", ["", "has space.com", "ftp://x.com", "-bad.com", "x.com/path", "x..com"])
def test_domain_rejects_other_shapes(value):
    with pytest.raises(Rejected):
        validators.domain(value)


def test_email_and_name_validation():
    assert validators.email(" ada@example.com ") == "ada@example.com"
    for bad in ("ada", "ada@", "@example.com", "a b@example.com", "ada@example"):
        with pytest.raises(Rejected):
            validators.email(bad)
    assert validators.person_name(" Ada Lovelace ") == "Ada Lovelace"
    with pytest.raises(Rejected):
        validators.person_name("Ada\nLovelace")
    with pytest.raises(Rejected):
        validators.person_name("   ")


def test_mask_hint_shows_four_characters_of_a_long_value_and_none_of_a_short_one():
    assert mask_hint("tok-live-0123456789abcd") == "…abcd"
    assert mask_hint("twelve-chars") == "…hars"
    assert mask_hint("short") == "…" and mask_hint("elevenchars") == "…"
    assert mask_hint("") == "" and mask_hint(None) == ""
