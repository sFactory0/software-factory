"""The credentials location report is read-only and never exposes credential material."""

from dataclasses import dataclass

import pytest

from sandbox.host_key import _doctor
from sandbox.host_key._credential_report import run_credential_locations


DATABASE_URL = "postgresql://user:db-password@data.example.test:5432/app?sslmode=verify-full&sslrootcert=ca.crt"
S3_ENDPOINT = "https://s3-data.example.test:8333"
AWS_SECRET = "aws-secret-SENTINEL-19ab"


@dataclass
class File:
    path: str
    content: bytes
    sha: str = "sha"


class FakeStore:
    def __init__(self, files):
        self.files = {file.path: file for file in files}
        self.writes = []
        self.deletes = []

    def list_tree(self):
        return [{"path": path, "type": "blob"} for path in self.files]

    def read(self, path):
        return self.files.get(path)


def file(repo, name, text):
    return File(f"env/{repo}/{name}", text.encode())


def decode(ciphertext):
    return ciphertext


def test_report_finds_declared_credentials_using_staging_hosts_and_lists_factory_app_db(capsys):
    store = FakeStore([
        file("checkout", "staging.env", f"DATABASE_URL={DATABASE_URL}\nAWS_ENDPOINT_URL_S3={S3_ENDPOINT}\n"),
        file("checkout", "default.env", f"AWS_SECRET_ACCESS_KEY={AWS_SECRET}\nAWS_ENDPOINT_URL_S3={S3_ENDPOINT}\n"),
        file("checkout", "dev.env", f"DATABASE_URL={DATABASE_URL}\n"),
        file("other", "default.env", "DATABASE_URL=postgresql://external.example.test/db\n"),
    ])
    code = _doctor.main(
        ["credential-locations"], store=store, decrypt=decode,
        apps=[{"app": "Old scratch app", "database": "scratch_db"}],
    )
    out, err = capsys.readouterr()
    assert code == 1
    assert "checkout" in out and "default.env" in out and "dev.env" in out
    assert "AWS_ENDPOINT_URL_S3" in out and "DATABASE_URL" in out
    assert "Factory App Old scratch app  database scratch_db" in out and "1 Factory App database(s) found." in out
    assert "other  default.env" not in out and "checkout  staging.env" not in out
    assert DATABASE_URL not in out and AWS_SECRET not in out and S3_ENDPOINT not in out
    assert "data.example.test" not in out and "s3-data.example.test" not in out
    assert out and not err and store.writes == [] and store.deletes == []


def test_report_never_leaks_any_value_even_when_an_error_contains_it(capsys):
    store = FakeStore([
        file("checkout", "staging.env", f"DATABASE_URL={DATABASE_URL}\nAWS_ENDPOINT_URL_S3={S3_ENDPOINT}\n"),
        file("checkout", "default.env", f"AWS_SECRET_ACCESS_KEY={AWS_SECRET}\n"),
    ])

    def broken_decrypt(_ciphertext):
        raise RuntimeError(f"decode failed for {AWS_SECRET} at {S3_ENDPOINT}")

    with pytest.raises(RuntimeError) as raised:
        run_credential_locations(store=store, decrypt=broken_decrypt, apps=[])
    code = _doctor.main(["credential-locations"], store=store, decrypt=broken_decrypt, apps=[])
    out, err = capsys.readouterr()
    text = out + err + str(raised.value)
    assert code == 1
    assert DATABASE_URL not in text and AWS_SECRET not in text and S3_ENDPOINT not in text
    assert "RuntimeError" in text and "could not be completed" in text


def test_non_staging_files_are_decrypted_with_the_resolved_default_key(monkeypatch):
    from sandbox.host_key import _credential_report

    seen = []
    monkeypatch.setattr(_credential_report, "resolve_age_key", lambda explicit=None: "DEFAULT-KEY-SENTINEL")

    def decrypt(ciphertext, age_private_key=None, target_filename=None):
        seen.append((age_private_key, target_filename))
        return ciphertext

    monkeypatch.setattr("sandbox.env_store.decrypt_sops_payload", decrypt)
    store = FakeStore([file("checkout", "default.env", "KEY=1\n")])

    assert _credential_report._decode_file(store, "checkout", "default.env", age_key=None) == {"KEY": "1"}
    assert seen == [("DEFAULT-KEY-SENTINEL", "default.env")]
