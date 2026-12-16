"""The device-bound encrypted bundle and the installer that consumes it."""

from __future__ import annotations

import base64
import hashlib
import os
import secrets
import subprocess
import tempfile
from importlib.resources import files
from pathlib import Path

from ..host_config import _factory_host, github_org
from ._models import DeviceRecord


class BundleError(RuntimeError):
    """A refused or impossible bundle build; the message is safe to show the operator."""


def public_origin() -> str | None:
    """The public Factory Backend origin a device can reach from outside the Factory Host."""
    from urllib.parse import urlsplit

    explicit = (os.environ.get("FACTORY_PUBLIC_URL") or "").strip().rstrip("/")
    if explicit:
        parsed = urlsplit(explicit)
        if parsed.path not in ("", "/") or parsed.query or parsed.fragment or not parsed.hostname:
            return None
        if parsed.scheme == "https":
            return explicit
        if parsed.scheme == "http" and parsed.hostname in {"127.0.0.1", "localhost", "::1"}:
            return explicit
        return None
    domain = (os.environ.get("APPS_BASE_DOMAIN") or "").strip().strip("/")
    if not domain or "/" in domain:
        return None
    return f"https://{domain}"


def available_access() -> dict:
    """What the current saved Connections can deliver, without exposing any credential."""
    connection = _factory_host.load()
    from sandbox.github_app._runtime import connection_ready

    org = github_org()
    return {
        "factory_host": connection is not None,
        "github": connection_ready(),
        "organization": org,
        "host": connection.host if connection else None,
        "user": connection.user if connection else None,
        "port": connection.port if connection else None,
        "public_origin": public_origin(),
    }


def new_token() -> str:
    return secrets.token_urlsafe(32)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def matches(token: str, expected_hash: str | None) -> bool:
    if not token or not expected_hash:
        return False
    return secrets.compare_digest(token_hash(token), expected_hash)


def _b64(value: str | None) -> str:
    return base64.b64encode((value or "").encode("utf-8")).decode("ascii")


def bundle_text(record: DeviceRecord, *, client_token: str, origin: str) -> str:
    """A line-oriented bundle; multiline values are base64 so the installer needs no JSON parser."""
    connection = _factory_host.load()
    if connection is None:
        raise BundleError("Save and verify the Factory Host connection in Connections before installing device access.")
    from sandbox.github_app._runtime import connection_ready

    if not connection_ready():
        raise BundleError(
            "Connect a GitHub Organization in Connections before installing device access."
        )
    lines = [
        "format=2",
        f"device_id={record.id}",
        f"backend={origin}",
        f"client_token_b64={_b64(client_token)}",
        f"factory_host_host={connection.host}",
        f"factory_host_user={connection.user}",
        f"factory_host_port={connection.port}",
        f"factory_host_known_hosts_b64={_b64(_factory_host.known_hosts_text(connection))}",
        f"github_org={github_org() or ''}",
        f"issued_at={record.updated_at}",
    ]
    return "\n".join(lines) + "\n"


def valid_certificate(value: str | None) -> str | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text.startswith("-----BEGIN CERTIFICATE-----") or not text.endswith("-----END CERTIFICATE-----"):
        return None
    if len(text) > 16384 or "\x00" in text:
        return None
    return text + "\n"


def encrypt(certificate: str, payload: str, *, timeout: int = 30) -> str:
    """Encrypt the bundle to the device's self-signed certificate with S/MIME AES-256."""
    cert = valid_certificate(certificate)
    if cert is None:
        raise BundleError("The device did not send a valid encryption certificate.")
    with tempfile.TemporaryDirectory(prefix="trusted-device-bundle-") as directory:
        base = Path(directory)
        cert_path = base / "device.crt"
        payload_path = base / "bundle.env"
        output_path = base / "bundle.pem"
        cert_path.write_text(cert, encoding="utf-8")
        payload_path.write_text(payload, encoding="utf-8")
        command = [
            "openssl", "smime", "-encrypt", "-aes-256-cbc", "-binary", "-outform", "PEM",
            "-in", str(payload_path), "-out", str(output_path), str(cert_path),
        ]
        try:
            result = subprocess.run(command, capture_output=True, text=True, timeout=timeout, check=False)
        except FileNotFoundError:
            raise BundleError("OpenSSL is not installed on the Factory Host, so device access cannot be encrypted.") from None
        except subprocess.TimeoutExpired:
            raise BundleError("Encrypting device access timed out.") from None
        except OSError as exc:
            raise BundleError(f"Encrypting device access failed: {type(exc).__name__}.") from None
        if result.returncode != 0:
            raise BundleError("The device certificate could not encrypt access.")
        try:
            ciphertext = output_path.read_text(encoding="utf-8")
        except OSError:
            raise BundleError("The encrypted device bundle could not be read.") from None
    if not ciphertext.startswith("-----BEGIN PKCS7-----") and not ciphertext.startswith("-----BEGIN CMS-----"):
        raise BundleError("The encrypted device bundle has an unexpected format.")
    if len(ciphertext) > 131072:
        raise BundleError("The encrypted device bundle is unexpectedly large.")
    return ciphertext


def installer_script() -> str:
    return files(__package__).joinpath("installer.sh").read_text(encoding="utf-8")
