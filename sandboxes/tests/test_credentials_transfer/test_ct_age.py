"""The encryption module: always encrypted, age-compatible, one answer for every way a file can fail to open."""

import pytest

from ct_support import AGE_AVAILABLE, age_decrypt
from sandbox import age_passphrase as age

PASSPHRASE = "correct horse battery staple"


@pytest.mark.parametrize("armored", [True, False])
def test_round_trip(armored):
    data = age.encrypt(b"secret-payload-123", PASSPHRASE, armored=armored)
    assert b"secret-payload-123" not in data and age.looks_encrypted(data)
    assert age.decrypt(data, PASSPHRASE) == b"secret-payload-123"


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
    with pytest.raises(age.NotDecryptable):
        age.decrypt(sealed, padded.strip() or "a")


def test_a_wrong_passphrase_and_a_damaged_file_answer_alike():
    good = age.encrypt(b"payload", PASSPHRASE, armored=True)
    binary = age.encrypt(b"payload", PASSPHRASE)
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
def test_the_standard_age_command_opens_the_file(tmp_path, armored):
    path = tmp_path / "file.age"
    path.write_bytes(age.encrypt(b"hello from the factory", PASSPHRASE, armored=armored))
    assert age_decrypt(path, PASSPHRASE, tmp_path / "out") == 0
    assert (tmp_path / "out").read_bytes() == b"hello from the factory"
    assert age_decrypt(path, "not the passphrase", tmp_path / "out2") != 0
