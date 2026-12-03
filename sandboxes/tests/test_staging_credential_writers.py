"""Temporary source guard for the remaining local Staging Credential writers."""

from pathlib import Path
import re

from sandbox.staging_env import STAGING_CREDENTIAL_KEYS


ROOT = Path(__file__).resolve().parents[2]

# Remove each entry with its named migration slice; these are the only known legacy local writers.
WRITER_ALLOWLIST = {
    # #298 Builder removes this entry.
    "sandboxes/sandbox/apps/_sandbox_t3.py": ("provision_optional_database", "#298 Builder"),
    # #299 create-app/create-db/create-s3 removes this entry.
    "sandboxes/sandbox/app_scaffolder/_cloud.py": ("wire_cloud_resources", "#299 create-app/create-db/create-s3"),
    # #299 create-app/create-db/create-s3 removes this entry.
    "sandboxes/scripts/create_db.py": ("main", "#299 create-app/create-db/create-s3"),
    # #299 create-app/create-db/create-s3 removes this entry.
    "sandboxes/scripts/create_s3.py": ("main", "#299 create-app/create-db/create-s3"),
}

_KEY_PATTERN = r"\b(?:" + "|".join(re.escape(key.name) for key in STAGING_CREDENTIAL_KEYS) + r")\b"
KEYS = re.compile(_KEY_PATTERN)


def test_non_test_source_writers_are_explicitly_allowlisted_until_their_slice_removes_them():
    found = set()
    for path in (ROOT / "sandboxes").rglob("*.py"):
        if "tests" in path.parts:
            continue
        text = path.read_text(errors="replace")
        writes_s3_env = re.search(r"(?m)^\s*(?:\w+\s*=\s*)?write_s3_env_vars\(", text)
        if (KEYS.search(text) and ("update_env_file(" in text or 'DATABASE_URL=\\"' in text)) or writes_s3_env:
            found.add(path.relative_to(ROOT).as_posix())

    assert found == set(WRITER_ALLOWLIST), f"Update the Staging Credential writer allowlist: {sorted(found ^ set(WRITER_ALLOWLIST))}"
    for relative, (function_name, slice_name) in WRITER_ALLOWLIST.items():
        source = (ROOT / relative).read_text()
        assert function_name in source
        assert slice_name.startswith("#"), f"{relative} must name its removal slice"
