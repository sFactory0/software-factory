"""The Resource Plane credential names have one typed declaration."""

from pathlib import Path
import re

from sandbox.staging_env import STAGING_CREDENTIAL_KEYS


ROOT = Path(__file__).resolve().parents[2]


def test_resource_plane_credential_key_names_are_declared_once_and_consumed_from_the_table():
    expected = {
        "DATABASE_URL",
        "AWS_ACCESS_KEY_ID",
        "AWS_SECRET_ACCESS_KEY",
        "AWS_ENDPOINT_URL_S3",
        "AWS_REGION",
        "S3_BUCKET_NAME",
    }
    key_names = [entry.name for entry in STAGING_CREDENTIAL_KEYS]
    names = set(key_names)
    assert len(key_names) == len(expected)
    assert names == expected

    sources = [
        ROOT / "sandboxes/sandbox/projects/_provision.py",
        ROOT / "sandboxes/sandbox/s3_host.py",
    ]
    literals = re.compile(r"\b(?:DATABASE_URL|AWS_ACCESS_KEY_ID|AWS_SECRET_ACCESS_KEY|AWS_ENDPOINT_URL_S3|AWS_REGION|S3_BUCKET_NAME)\b")
    for source in sources:
        code = re.sub(r"(?m)^\s*#.*$", "", source.read_text())
        assert not literals.search(code), f"{source.relative_to(ROOT)} repeats a credential key name"
