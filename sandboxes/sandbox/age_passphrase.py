"""Passphrase encryption in the age format, shared by off-host backups and ``modal-sandbox state backup``.

There is no unencrypted path through this module: ``encrypt`` always asks for a passphrase and always returns an age
file, which the standard ``age -d`` command opens without the Factory. Every failure is fixed text, because an
exception from the crypto layer is not something to put in a response or a log next to a passphrase.

Python cannot wipe a ``str`` or ``bytes`` it has handed out, so nothing here pretends to; callers just keep the
plaintext no longer than they need it.
"""

import base64
import binascii

# Why 12: the file can be attacked offline, with no rate limit, by anyone who gets a copy. age's scrypt makes each
# guess cost about a second and a few hundred megabytes of memory, which defeats a short guessable passphrase only
# slightly and a random 12-character one completely. The cap only bounds the work a request can ask for.
MIN_PASSPHRASE_LENGTH = 12
MAX_PASSPHRASE_LENGTH = 1024

_BINARY_HEADER = b"age-encryption.org/v1\n"
_ARMOR_BEGIN = b"-----BEGIN AGE ENCRYPTED FILE-----"
_ARMOR_END = b"-----END AGE ENCRYPTED FILE-----"


class InvalidPassphrase(ValueError):
    """The passphrase cannot be used to encrypt; the message is fixed text and states the rule."""


class NotDecryptable(Exception):
    """The file could not be opened with this passphrase; the message is fixed text."""


class NotAnAgeFile(NotDecryptable):
    """The bytes are not an age file at all, which age itself reports before it ever asks for a passphrase."""


def check_passphrase(passphrase: object) -> str:
    """The passphrase if it may be used to encrypt, else ``InvalidPassphrase``. It is never altered or trimmed."""
    if not isinstance(passphrase, str) or not passphrase:
        raise InvalidPassphrase("Enter a passphrase.")
    if len(passphrase) < MIN_PASSPHRASE_LENGTH:
        raise InvalidPassphrase(f"The passphrase must be at least {MIN_PASSPHRASE_LENGTH} characters.")
    if len(passphrase) > MAX_PASSPHRASE_LENGTH:
        raise InvalidPassphrase(f"The passphrase must be at most {MAX_PASSPHRASE_LENGTH} characters.")
    return passphrase


def looks_encrypted(data: bytes) -> bool:
    """True for an age file, binary or armored, judged by its first bytes only."""
    head = data[:64].lstrip()
    return head.startswith(_BINARY_HEADER) or head.startswith(_ARMOR_BEGIN)


def encrypt(data: bytes, passphrase: str, *, armored: bool = False) -> bytes:
    """``data`` encrypted to ``passphrase`` as an age file; ``armored`` gives the text form safe to paste or upload."""
    check_passphrase(passphrase)
    try:
        # Imported here so that loading callers never needs the package; only encryption does.
        import pyrage

        return pyrage.passphrase.encrypt(data, passphrase, armored)
    except Exception:
        raise InvalidPassphrase("The file could not be encrypted.") from None


def decrypt(data: bytes, passphrase: str) -> bytes:
    """The plaintext of an age file. A wrong passphrase and a damaged file give the same answer on purpose."""
    if not isinstance(passphrase, str) or not passphrase or len(passphrase) > MAX_PASSPHRASE_LENGTH:
        raise NotDecryptable("The file could not be decrypted. Check the passphrase and that the file is intact.")
    if not looks_encrypted(data):
        raise NotAnAgeFile("This is not a passphrase-encrypted file.")
    try:
        import pyrage

        return pyrage.passphrase.decrypt(_binary(data), passphrase)
    except Exception:
        raise NotDecryptable("The file could not be decrypted. Check the passphrase and that the file is intact.") from None


def _binary(data: bytes) -> bytes:
    """An armored file as the binary age file inside it; a binary one unchanged."""
    stripped = data.strip()
    if not stripped.startswith(_ARMOR_BEGIN):
        return data
    lines = stripped.splitlines()
    if len(lines) < 3 or lines[-1].strip() != _ARMOR_END:
        raise NotDecryptable("The file could not be decrypted. Check the passphrase and that the file is intact.")
    try:
        return base64.b64decode(b"".join(line.strip() for line in lines[1:-1]), validate=True)
    except (binascii.Error, ValueError):
        raise NotDecryptable("The file could not be decrypted. Check the passphrase and that the file is intact.") from None
