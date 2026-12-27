"""The encryption module: always encrypted, age-compatible, one answer for every way a file can fail to open."""

import pytest

from age_support import AGE_AVAILABLE, age_decrypt
from sandbox import age_passphrase as age

PASSPHRASE = "correct horse battery staple"
PLAIN = b"secret-payload-123"


@pytest.fixture(scope="module")
def sealed_files() -> dict:
    """One real armored and one real binary age file of PLAIN, each encrypted once per module. The bytes are immutable."""
    return {True: age.encrypt(PLAIN, PASSPHRASE, armored=True), False: age.encrypt(PLAIN, PASSPHRASE)}


@pytest.mark.parametrize("armored", [True, False])
def test_round_trip(sealed_files, armored):
    data = sealed_files[armored]
    assert PLAIN not in data and age.looks_encrypted(data)
    assert age.decrypt(data, PASSPHRASE) == PLAIN


def test_the_minimum_length_is_enforced_and_nothing_is_trimmed():
    for bad in ("", "short", "x" * (age.MIN_PASSPHRASE_LENGTH - 1), None, 12345):
        with pytest.raises(age.InvalidPassphrase):
            age.encrypt(b"x", bad)
    with pytest.raises(age.InvalidPassphrase):
        age.encrypt(b"x", "y" * (age.MAX_PASSPHRASE_LENGTH + 1))
    # Spaces count: a passphrase of padding is accepted exactly as typed and must be typed again exactly.
    padded = " " * age.MIN_PASSPHRASE_LENGTH
    sealed = age.encrypt(b"x", padded)
    assert age.decrypt(sealed, padded) == b"x"
    # The trimmed form is empty, which decrypt refuses before it opens the file.
    with pytest.raises(age.NotDecryptable):
        age.decrypt(sealed, padded.strip())


def test_a_wrong_passphrase_and_a_damaged_file_answer_alike(sealed_files):
    good, binary = sealed_files[True], sealed_files[False]
    messages = set()
    for data, passphrase in [(good, "another passphrase!"), (binary, "another passphrase!"), (binary[:-6], PASSPHRASE),
                             (binary[:40], PASSPHRASE), (good[:-60], PASSPHRASE), (good[:90] + b"QUJD" + good[94:], PASSPHRASE),
                             (binary, ""), (binary, None)]:
        with pytest.raises(age.NotDecryptable) as raised:
            age.decrypt(data, passphrase)
        messages.add(str(raised.value))
    assert len(messages) == 1
    assert PASSPHRASE not in messages.pop()


def test_something_that_is_not_an_age_file_is_said_so():
    for data in (b"", b"SQLite format 3\x00", b'{"kind": "x"}'):
        with pytest.raises(age.NotAnAgeFile):
            age.decrypt(data, PASSPHRASE)


@pytest.mark.skipif(not AGE_AVAILABLE, reason="the age command is not installed")
@pytest.mark.parametrize("armored", [True, False])
def test_the_standard_age_command_opens_the_file(tmp_path, sealed_files, armored):
    path = tmp_path / "file.age"
    path.write_bytes(sealed_files[armored])
    assert age_decrypt(path, PASSPHRASE, tmp_path / "out") == 0
    assert (tmp_path / "out").read_bytes() == PLAIN
    assert age_decrypt(path, "not the passphrase", tmp_path / "out2") != 0
