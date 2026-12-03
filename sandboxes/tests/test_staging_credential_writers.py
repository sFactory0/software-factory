"""Temporary source guard for the remaining local Staging Credential writers."""

from pathlib import Path
import re

from sandbox.staging_env import STAGING_CREDENTIAL_KEYS


ROOT = Path(__file__).resolve().parents[2]

# No legacy local Staging Credential writer remains.
WRITER_ALLOWLIST = {}

_KEY_PATTERN = r"\b(?:" + "|".join(re.escape(key.name) for key in STAGING_CREDENTIAL_KEYS) + r")\b"
KEYS = re.compile(_KEY_PATTERN)


def test_non_test_source_writers_are_explicitly_allowlisted_until_their_slice_removes_them():
    found = set()
    for path in (ROOT / "sandboxes").rglob("*.py"):
        if "tests" in path.parts:
            continue
        text = path.read_text(errors="replace")
        writes_s3_env = re.search(r"(?m)^\s*(?:\w+\s*=\s*)?write_s3_env_vars\(", text)
        local_env_write = re.search(r"(?i)(?:\.env['\"]|['\"]\.env['\"])[^\n]{0,120}(?:write_text|write_bytes|open\(|push_repo_env)", text)
        default_env_write = re.search(r"(?i)default\.env[^\n]{0,120}(?:write_text|write_bytes|open\(|push_repo_env)", text)
        if (KEYS.search(text) and (
            "update_env_file(" in text or 'DATABASE_URL=\\"' in text or local_env_write or default_env_write
        )) or writes_s3_env:
            found.add(path.relative_to(ROOT).as_posix())

    assert found == set(WRITER_ALLOWLIST), f"Update the Staging Credential writer allowlist: {sorted(found ^ set(WRITER_ALLOWLIST))}"
