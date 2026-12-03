"""Source guard against writing Staging Credentials outside staging.env."""

from pathlib import Path
import re

from sandbox.staging_env import STAGING_CREDENTIAL_KEYS


ROOT = Path(__file__).resolve().parents[2]

# No legacy local Staging Credential writer remains.
WRITER_ALLOWLIST = {}

_KEY_PATTERN = r"\b(?:" + "|".join(re.escape(key.name) for key in STAGING_CREDENTIAL_KEYS) + r")\b"
KEYS = re.compile(_KEY_PATTERN)


def _writes_staging_credential_outside_staging_env(text: str) -> bool:
    if not KEYS.search(text):
        return False
    direct_assignment = re.search(
        r"\b(?:DATABASE_URL|AWS_ACCESS_KEY_ID|AWS_SECRET_ACCESS_KEY|AWS_ENDPOINT_URL_S3|S3_BUCKET_NAME)\s*=\s*['\"]",
        text,
    )
    known_writer = "update_env_file(" in text or "write_s3_env_vars(" in text or direct_assignment
    vault_writer = "default.env" in text and "push_repo_env(" in text
    return known_writer or vault_writer


def test_writer_detector_catches_local_and_vault_env_writes():
    assert _writes_staging_credential_outside_staging_env(
        'DATABASE_URL="resource-plane-url"\nenv_file = Path(".env")\nenv_file.write_text(content)'
    )
    assert _writes_staging_credential_outside_staging_env(
        'AWS_ACCESS_KEY_ID = value\ndefault_env = "default.env"\npush_repo_env(env_file=default_env)'
    )
    assert not _writes_staging_credential_outside_staging_env(
        'LOCAL_DATABASE_URL="postgres://postgres:postgres@localhost:5432/app"\n'
        'env_file = Path(".env")\nenv_file.write_text(content)'
    )


def test_non_test_source_writers_match_the_empty_allowlist():
    found = set()
    for path in (ROOT / "sandboxes").rglob("*.py"):
        if "tests" in path.parts:
            continue
        text = path.read_text(errors="replace")
        if _writes_staging_credential_outside_staging_env(text):
            found.add(path.relative_to(ROOT).as_posix())

    assert found == set(WRITER_ALLOWLIST), f"Update the Staging Credential writer allowlist: {sorted(found ^ set(WRITER_ALLOWLIST))}"
