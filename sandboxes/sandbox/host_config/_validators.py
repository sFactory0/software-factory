"""Validators for registered keys: each returns the normalized value or raises ``Rejected`` with fixed text."""

import base64
import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ._errors import Rejected

MAX_VALUE_LENGTH = 8192

_EMAIL = re.compile(r"^[^@\s<>]+@[^@\s<>]+\.[^@\s<>]+$")
_TIMEZONE = re.compile(r"^[A-Za-z][A-Za-z0-9_+\-]*(/[A-Za-z0-9_+\-]+)*$")
_DOMAIN = re.compile(r"^(https?://)?([A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?)(\.[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*(:\d{1,5})?$")
_DOCKER_HUB_HOSTS = frozenset({"docker.io", "registry-1.docker.io", "index.docker.io"})
_DOCKER_HUB_COMPONENT = re.compile(r"^[a-z0-9]+(?:[._-][a-z0-9]+)*$")
_VOLUME_PREFIX = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_GITHUB_ORG = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")
_SSH_KEY_TYPES = frozenset({
    "ssh-ed25519", "ssh-rsa", "ecdsa-sha2-nistp256", "ecdsa-sha2-nistp384", "ecdsa-sha2-nistp521",
    "sk-ssh-ed25519@openssh.com", "sk-ecdsa-sha2-nistp256@openssh.com",
})
_SSH_HOST = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]*$")
_SSH_USER = re.compile(r"^[A-Za-z_][A-Za-z0-9._-]{0,63}$")
_PRIVATE_KEY_HEADER = re.compile(r"^-----BEGIN (?:OPENSSH|RSA|EC|DSA) PRIVATE KEY-----$", re.MULTILINE)
_PRIVATE_KEY_FOOTER = re.compile(r"^-----END (?:OPENSSH|RSA|EC|DSA) PRIVATE KEY-----$", re.MULTILINE)
_APP_PRIVATE_KEY_HEADER = re.compile(r"^-----BEGIN (?:RSA )?PRIVATE KEY-----$", re.MULTILINE)
_APP_PRIVATE_KEY_FOOTER = re.compile(r"^-----END (?:RSA )?PRIVATE KEY-----$", re.MULTILINE)


def _single_line(value: str, label: str, limit: int) -> str:
    value = value.strip()
    if not value:
        raise Rejected(f"Enter {label}.")
    if len(value) > limit:
        raise Rejected(f"{label[0].upper()}{label[1:]} must be at most {limit} characters.")
    if any(ord(char) < 32 or ord(char) == 127 for char in value):
        raise Rejected(f"{label[0].upper()}{label[1:]} must be a single line of printable characters.")
    return value


def text(value: str) -> str:
    """Any single-line value; used for credentials whose format is checked by a verify hook instead."""
    return _single_line(value, "a value", MAX_VALUE_LENGTH)


def person_name(value: str) -> str:
    return _single_line(value, "a name", 200)


def email(value: str) -> str:
    value = _single_line(value, "an email address", 254)
    if not _EMAIL.match(value):
        raise Rejected("Enter an email address such as name@example.com.")
    return value


def timezone(value: str) -> str:
    value = _single_line(value, "a timezone", 64)
    # The pattern keeps ZoneInfo from resolving anything other than an IANA key (no paths, no dots).
    if not _TIMEZONE.match(value):
        raise Rejected("Enter an IANA timezone such as Europe/Berlin.")
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        raise Rejected("Enter an IANA timezone such as Europe/Berlin.") from None
    return value


def domain(value: str) -> str:
    value = _single_line(value, "a domain", 253)
    if not _DOMAIN.match(value):
        raise Rejected("Enter a domain such as sandboxes.example.com, optionally with http:// or https://.")
    return value


def docker_image_repository(value: str) -> str:
    """A public Docker Hub repository for Docker Cloud, normalized to ``docker.io/<account>/<repository>``."""
    value = _single_line(value, "a Docker image repository", 255)
    parts = value.split("/")
    if len(parts) != 3:
        raise Rejected(
            "Enter a public Docker Hub repository such as docker.io/<account>/software-factory-environment."
        )
    host, account, repository = parts
    if host not in _DOCKER_HUB_HOSTS:
        raise Rejected(
            "Enter a public Docker Hub repository such as docker.io/<account>/software-factory-environment. "
            "Docker Cloud launches pull the Docker Hub mirror, not ghcr.io or dhi.io."
        )
    if not (_DOCKER_HUB_COMPONENT.fullmatch(account) and _DOCKER_HUB_COMPONENT.fullmatch(repository)):
        raise Rejected(
            "Use lowercase letters, digits, and single '.', '_' or '-' separators in the Docker Hub account and repository."
        )
    return f"docker.io/{account}/{repository}"


def volume_prefix(value: str) -> str:
    """A Modal working-Volume prefix: the working Volumes are ``<prefix>-a`` and ``<prefix>-c``, at most 64 characters."""
    value = _single_line(value, "a prefix", 61)
    if not _VOLUME_PREFIX.match(value):
        raise Rejected("Use letters, digits, dots, dashes, and underscores only.")
    return value


def ssh_public_key(value: str) -> str:
    """One OpenSSH public key line whose encoded blob names the same key type as its prefix."""
    value = _single_line(value, "an SSH public key", 4096)
    parts = value.split(None, 2)
    message = "Enter one OpenSSH public key line such as ssh-ed25519 AAAA… comment."
    if len(parts) < 2 or parts[0] not in _SSH_KEY_TYPES:
        raise Rejected(message)
    try:
        blob = base64.b64decode(parts[1], validate=True)
    except ValueError:
        raise Rejected(message) from None
    prefix = parts[0].encode()
    # The blob starts with a length-prefixed copy of the key type; a mismatch means a corrupted or foreign line.
    if len(blob) < 4 + len(prefix) or blob[:4] != len(prefix).to_bytes(4, "big") or blob[4:4 + len(prefix)] != prefix:
        raise Rejected(message)
    return value


def ssh_host(value: str) -> str:
    """A host name or IP address that ssh-keyscan and ssh accept as one argument, never an option."""
    value = _single_line(value, "an SSH host name or address", 255)
    if not _SSH_HOST.match(value):
        raise Rejected("Enter an SSH host name or IP address such as factory.example.com or 203.0.113.10.")
    return value


def ssh_user(value: str) -> str:
    value = _single_line(value, "an SSH user", 64)
    if not _SSH_USER.match(value):
        raise Rejected("Enter an SSH user name such as root: letters, digits, dots, dashes, and underscores only.")
    return value


def ssh_port(value: str) -> str:
    value = _single_line(value, "an SSH port", 5)
    if not value.isdigit() or not 1 <= int(value) <= 65535:
        raise Rejected("Enter an SSH port between 1 and 65535.")
    return str(int(value))


def ssh_private_key(value: str) -> str:
    """One unencrypted OpenSSH or PEM private key, normalized to a trailing newline."""
    text = value.replace("\r\n", "\n").strip() + "\n"
    message = "Paste one unencrypted SSH private key, from the BEGIN line through the END line."
    if len(text) > MAX_VALUE_LENGTH * 2:
        raise Rejected("The SSH private key is too long.")
    if "\x00" in text or not _PRIVATE_KEY_HEADER.search(text) or not _PRIVATE_KEY_FOOTER.search(text):
        raise Rejected(message)
    if "ENCRYPTED" in text.splitlines()[0] or "Proc-Type: 4,ENCRYPTED" in text:
        raise Rejected("Use an unencrypted SSH private key: an encrypted key cannot be verified without its passphrase.")
    return text


def ssh_fingerprint(value: str) -> str:
    """One OpenSSH SHA256 fingerprint as ``ssh-keyscan`` shows it (without a key type prefix)."""
    value = _single_line(value, "a host key fingerprint", 128)
    if not value.startswith("SHA256:") or any(char.isspace() for char in value):
        raise Rejected("Confirm each host key by its SHA256: fingerprint.")
    return value


def github_org(value: str) -> str:
    """A GitHub user or organization login: letters, digits, and single hyphens inside, at most 39 characters."""
    value = _single_line(value, "a GitHub organization", 39)
    if not _GITHUB_ORG.match(value):
        raise Rejected("Enter a GitHub organization or user name such as acme: letters, digits, and hyphens only.")
    return value


def github_token(value: str) -> str:
    """One token with no whitespace; GitHub itself decides whether it is valid."""
    value = _single_line(value, "a GitHub token", 255)
    if any(char.isspace() for char in value):
        raise Rejected("A GitHub token has no spaces. Paste only the token.")
    return value


def github_app_id(value: str) -> str:
    """The numeric App ID GitHub shows on the App's settings page."""
    value = _single_line(value, "the GitHub App ID", 20)
    if not value.isdigit():
        raise Rejected("Enter the GitHub App ID: digits only.")
    return value


def github_app_installation_id(value: str) -> str:
    """The numeric installation ID for the App on the Factory's organization."""
    value = _single_line(value, "the GitHub App installation ID", 20)
    if not value.isdigit():
        raise Rejected("Enter the GitHub App installation ID: digits only.")
    return value


def github_app_private_key(value: str) -> str:
    """One unencrypted PEM private key, normalized to LF line endings."""
    text = value.replace("\r\n", "\n").replace("\r", "\n").strip()
    message = "Paste the GitHub App private key, from the BEGIN line through the END line."
    if not text:
        raise Rejected("Paste the GitHub App private key.")
    if len(text) > 16384:
        raise Rejected("The GitHub App private key is too long.")
    if "\x00" in text or not _APP_PRIVATE_KEY_HEADER.search(text) or not _APP_PRIVATE_KEY_FOOTER.search(text):
        raise Rejected(message)
    if "ENCRYPTED" in text.splitlines()[0] or "Proc-Type: 4,ENCRYPTED" in text:
        raise Rejected("Use an unencrypted GitHub App private key.")
    return text


def api_key(value: str) -> str:
    """One printable ASCII token, so a key can be sent as an HTTP header value."""
    value = _single_line(value, "an API key", 512)
    if not value.isascii() or any(char.isspace() for char in value):
        raise Rejected("An API key has no spaces. Paste only the key.")
    return value


_WHOLE_NUMBER = re.compile(r"[0-9]{1,6}")


def _whole_number(label: str, low: int, high: int):
    def check(value: str) -> str:
        value = _single_line(value, label, 16)
        if not _WHOLE_NUMBER.fullmatch(value) or not low <= int(value) <= high:
            raise Rejected(f"Enter a whole number from {low} to {high}.")
        return str(int(value))

    return check


# The upper bounds are sanity limits for a typed value; a backend still refuses a limit it cannot provide.
cpu_count = _whole_number("a CPU count", 1, 1024)
memory_gib = _whole_number("a memory size in GiB", 1, 1024)


def choice(options: tuple[str, ...]):
    """A value that must be one of ``options``."""
    def check(value: str) -> str:
        value = _single_line(value, "a choice", 64)
        if value not in options:
            raise Rejected(f"Choose one of: {', '.join(options)}.")
        return value

    return check
