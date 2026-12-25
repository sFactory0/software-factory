"""Record encryption, key-file custody and env parsing (ADR 0241)."""

from __future__ import annotations

import stat
from pathlib import Path

import pyrage
import pytest

from sandbox.config import parse_env_file
from secrets_store_api import _crypto, _envfile
from secrets_store_api._envfile import parse


def test_ciphertext_hides_plaintext_and_opens_only_with_its_identity() -> None:
    identity = _crypto.generate_identity()
    ciphertext = _crypto.encrypt(b"TOKEN=very-secret-value\n", _crypto.recipient_of(identity))

    assert b"very-secret-value" not in ciphertext
    assert _crypto.decrypt(ciphertext, identity) == b"TOKEN=very-secret-value\n"
    with pytest.raises(pyrage.DecryptError):
        _crypto.decrypt(ciphertext, _crypto.generate_identity())


def test_key_file_is_private_and_leaves_no_temporary_file(tmp_path: Path) -> None:
    path = tmp_path / "keys" / "age.key"
    identity = _crypto.generate_identity()

    _crypto.write_identity_atomic(path, identity)

    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert str(_crypto.read_identity(path)) == str(identity)
    assert [entry.name for entry in path.parent.iterdir()] == ["age.key"]


def test_missing_key_file_is_no_key_rather_than_an_error(tmp_path: Path) -> None:
    assert _crypto.read_identity(tmp_path / "absent.key") is None


def test_key_file_that_holds_no_age_identity_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "age.key"
    path.write_text("this is not a key\n", encoding="utf-8")

    with pytest.raises(_crypto.KeyFileError):
        _crypto.read_identity(path)


@pytest.mark.parametrize(
    "text, expected",
    [
        ("A=1\nB=two\n", {"A": "1", "B": "two"}),
        ("# a comment\n\nexport C=3\n", {"C": "3"}),
        ("D='quoted value'\nE=\"double\"\n", {"D": "quoted value", "E": "double"}),
        ("F=with=equals\n", {"F": "with=equals"}),
    ],
)
def test_env_parse_reads_names_and_values(text: str, expected: dict[str, str]) -> None:
    assert _envfile.parse(text) == expected


def test_env_parse_agrees_with_the_factory_parser_on_multi_line_text() -> None:
    samples = [
        "A=1\nB=two\n",
        "# comment\n\nexport C=3\n",
        "D='quoted value'\nE=\"double\"\n",
        "F=with=equals\nG=\n",
    ]
    for text in samples:
        assert _envfile.parse(text) == parse_env_file(text), text


def test_env_parse_never_reads_a_host_file_named_by_its_text(tmp_path: Path) -> None:
    host_file = tmp_path / "host-only.txt"
    host_file.write_text("LEAK=from-the-host\n", encoding="utf-8")

    assert _envfile.parse(str(host_file)) == {}


def test_set_and_remove_edit_one_variable_and_keep_every_other_line() -> None:
    from secrets_store_api._envfile import remove_value, set_value
    text = "# header\nexport A=1\nB=two\n"

    edited = set_value(text, "A", "has space")
    assert edited == "# header\nA='has space'\nB=two\n"
    assert parse(edited) == {"A": "has space", "B": "two"}
    assert set_value(text, "C", "3") == "# header\nexport A=1\nB=two\nC=3\n"
    assert remove_value(text, "B") == ("# header\nexport A=1\n", True)
    assert remove_value(text, "Z") == (text, False)


@pytest.mark.parametrize("value", ["line\nbreak", "both ' and \" quotes"])
def test_values_that_the_factory_format_cannot_hold_are_refused(value: str) -> None:
    from secrets_store_api._envfile import set_value
    from secrets_store_api._schema import InvalidName
    with pytest.raises(InvalidName):
        set_value("", "A", value)


@pytest.mark.parametrize("name", ["1BAD", "has-dash", "a b", ""])
def test_variable_names_follow_the_shell_rule(name: str) -> None:
    from secrets_store_api._envfile import set_value
    from secrets_store_api._schema import InvalidName
    with pytest.raises(InvalidName):
        set_value("", name, "x")
