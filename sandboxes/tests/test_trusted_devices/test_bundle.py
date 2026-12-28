from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from sandbox.trusted_devices import _bundle
from sandbox.trusted_devices._bundle import BundleError, encrypt, public_origin
from sandbox.trusted_devices._models import DeviceRecord

pytestmark = pytest.mark.slow_sandbox


def _certificate(tmp_path: Path) -> tuple[str, Path]:
    key = tmp_path / "key.pem"
    cert = tmp_path / "cert.pem"
    subprocess.run(
        ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-keyout", str(key), "-out", str(cert),
         "-days", "1", "-nodes", "-subj", "/CN=test-device"],
        check=True, capture_output=True,
    )
    return cert.read_text(), key


def test_encrypt_round_trips_the_bundle(tmp_path):
    certificate, key = _certificate(tmp_path)
    ciphertext = encrypt(certificate, "format=1\ngithub_token_b64=c2VjcmV0\n")
    encrypted = tmp_path / "bundle.pem"
    encrypted.write_text(ciphertext)
    plain = subprocess.run(
        ["openssl", "smime", "-decrypt", "-binary", "-inform", "PEM", "-in", str(encrypted), "-inkey", str(key)],
        check=True, capture_output=True,
    )
    assert plain.stdout == b"format=1\ngithub_token_b64=c2VjcmV0\n"


def test_invalid_certificate_is_refused():
    with pytest.raises(BundleError):
        encrypt("not a certificate", "format=1\n")


def test_public_origin_prefers_an_explicit_url(monkeypatch):
    monkeypatch.setenv("APPS_BASE_DOMAIN", "factory.example.com")
    monkeypatch.delenv("FACTORY_PUBLIC_URL", raising=False)
    assert public_origin() == "https://factory.example.com"
    monkeypatch.setenv("FACTORY_PUBLIC_URL", "https://edge.example.com/")
    assert public_origin() == "https://edge.example.com"


def test_token_helpers_are_not_reversible():
    from sandbox.trusted_devices import _bundle

    token = _bundle.new_token()
    assert len(token) >= 32
    assert _bundle.matches(token, _bundle.token_hash(token))
    assert not _bundle.matches("wrong", _bundle.token_hash(token))
