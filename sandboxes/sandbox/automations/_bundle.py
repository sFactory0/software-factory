"""Committed-changes-only automation bundles, credential-path refusal, and host run artifacts."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import tempfile
import uuid

COMMIT_RE = re.compile(r"[0-9a-f]{40,64}\Z")
RUN_ID_RE = re.compile(r"[a-f0-9]{32}\Z")
BUNDLE_FILENAME = "result.bundle"
HEAD_FILENAME = "result.head"
METADATA_FILENAME = "bundle.json"
ARTIFACTS_DIRNAME = "artifacts"
BUNDLE_NO_CHANGES = 3
BUNDLE_CREDENTIAL_PATHS = 4
BUNDLE_MISSING_BASE = 5
BUNDLE_MISSING_HEAD = 6
BUNDLE_BASE_NOT_ANCESTOR = 7

# Repository convention keeps .env.example files as safe documentation and ignores real .env files.
SAFE_EXAMPLE_PATTERN = r"(^|/)\.env(\.[^/]*)?\.example$"
CREDENTIAL_PATH_PATTERN = (
    r"(^|/)(\.env(\.[^/]*)?|env-vault|\.secrets|\.credentials\.json|\.claude\.json|"
    r"opencode\.env|\.codex(-profile[^/]*)?|\.claude(-profile[^/]*)?|\.gemini|"
    r"\.antigravity(-[^/]*)?|\.opencode|\.t3(-storage)?)(/|$)"
    r"|(^|/)\.config/(opencode|sops)(/|$)"
    r"|(^|/)\.local/(share|state)/opencode(/|$)"
    r"|(^|/)(profiles|userdata)/(.*/)?(auth\.json|credentials\.json)(/|$)"
)
_SAFE_EXAMPLE = re.compile(SAFE_EXAMPLE_PATTERN, re.IGNORECASE)
_CREDENTIAL_PATH = re.compile(CREDENTIAL_PATH_PATTERN, re.IGNORECASE)


class BundleError(ValueError):
    """A named, safe refusal or integrity failure while preparing a publication bundle."""

    code = "bundle_error"


class CredentialPathError(BundleError):
    code = "credential_paths"


class MissingCommitError(BundleError):
    code = "missing_commit"


class InvalidBundleError(BundleError):
    code = "invalid_bundle"


@dataclass(frozen=True)
class BundleArtifact:
    path: Path
    run_id: str
    base_commit: str
    head_commit: str
    size_bytes: int
    sha256: str


def credential_path(path: str) -> bool:
    """Whether a repository-relative path names a credential location."""
    normalized = str(path).replace("\\", "/").strip()
    if not normalized or _SAFE_EXAMPLE.search(normalized):
        return False
    return bool(_CREDENTIAL_PATH.search(normalized))


def refuse_credential_paths(paths) -> None:
    if any(credential_path(path) for path in paths):
        raise CredentialPathError(
            "Automation bundle refused: committed changes include credential paths"
        )


def validate_base_commit(base) -> str:
    if not isinstance(base, str) or not COMMIT_RE.fullmatch(base):
        raise MissingCommitError("Automation bundle failed: base commit is unavailable")
    return base


def bundle_script(base: str) -> str:
    """Return the shell script that bundles only commits reachable from HEAD relative to base."""
    base = validate_base_commit(base)
    base_arg = shlex.quote(base)
    range_arg = shlex.quote(f"{base}..HEAD")
    verify_base = shlex.quote(f"{base}^{{commit}}")
    return (
        "set -eu; "
        f"rm -f /output/{BUNDLE_FILENAME} /output/{HEAD_FILENAME}; "
        f"if ! git -C /workspace rev-parse --verify {verify_base} >/dev/null 2>&1; then "
        "printf '%s\\n' 'Automation bundle failed: base commit is unavailable' >&2; "
        f"exit {BUNDLE_MISSING_BASE}; fi; "
        "if ! git -C /workspace rev-parse --verify 'HEAD^{commit}' >/dev/null 2>&1; then "
        "printf '%s\\n' 'Automation bundle failed: HEAD commit is unavailable' >&2; "
        f"exit {BUNDLE_MISSING_HEAD}; fi; "
        f"if ! git -C /workspace merge-base --is-ancestor {base_arg} HEAD; then "
        "printf '%s\\n' 'Automation bundle failed: base commit is not an ancestor of HEAD' >&2; "
        f"exit {BUNDLE_BASE_NOT_ANCESTOR}; fi; "
        f"if git -C /workspace diff --quiet {base_arg} HEAD; then exit {BUNDLE_NO_CHANGES}; fi; "
        f"if git -C /workspace -c core.quotePath=false diff --name-only --no-renames {base_arg} HEAD "
        f"| grep -Ev {shlex.quote(SAFE_EXAMPLE_PATTERN)} "
        f"| grep -Eiq {shlex.quote(CREDENTIAL_PATH_PATTERN)}; then "
        "printf '%s\\n' 'Automation bundle refused: committed changes include credential paths' >&2; "
        f"exit {BUNDLE_CREDENTIAL_PATHS}; fi; "
        f"git -C /workspace -c core.hooksPath=/dev/null bundle create /output/{BUNDLE_FILENAME} {range_arg}; "
        f"git -C /workspace rev-parse --verify 'HEAD^{{commit}}' > /output/{HEAD_FILENAME}"
    )


def raise_bundle_failure(code: int) -> None:
    failures = {
        BUNDLE_CREDENTIAL_PATHS: (
            CredentialPathError,
            "Automation bundle refused: committed changes include credential paths",
        ),
        BUNDLE_MISSING_BASE: (
            MissingCommitError,
            "Automation bundle failed: base commit is unavailable",
        ),
        BUNDLE_MISSING_HEAD: (
            MissingCommitError,
            "Automation bundle failed: HEAD commit is unavailable",
        ),
        BUNDLE_BASE_NOT_ANCESTOR: (
            MissingCommitError,
            "Automation bundle failed: base commit is not an ancestor of HEAD",
        ),
    }
    kind, message = failures.get(
        code, (InvalidBundleError, "Could not create a safe publication bundle")
    )
    raise kind(message)


def artifact_directory(root_dir, run_id: str) -> Path:
    if not isinstance(run_id, str) or not RUN_ID_RE.fullmatch(run_id):
        raise InvalidBundleError("Automation run identity is invalid")
    return Path(root_dir) / "automations" / "runs" / run_id / ARTIFACTS_DIRNAME


def _safe_directory(directory: Path) -> None:
    if directory.is_symlink():
        raise InvalidBundleError("Automation artifact directory is unsafe")
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    if directory.is_symlink() or not directory.is_dir():
        raise InvalidBundleError("Automation artifact directory is unsafe")


def transfer_artifact(container, name: str, destination: Path) -> None:
    """Copy one environment-produced artifact to a host path through the container seam."""
    destination = Path(destination)
    if destination.parent.is_symlink():
        raise InvalidBundleError("Automation artifact destination is unsafe")
    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        method = getattr(container, "transfer_artifact", None)
        if callable(method):
            method(name, destination)
        else:
            output = getattr(container, "output", None)
            if output is None:
                raise OSError("artifact unavailable")
            source = Path(output) / name
            if source.is_symlink() or not source.is_file():
                raise OSError("artifact unavailable")
            shutil.copyfile(source, destination)
    except OSError:
        raise InvalidBundleError("Automation bundle artifact transfer failed") from None
    if destination.is_symlink() or not destination.is_file():
        raise InvalidBundleError("Automation bundle artifact transfer failed")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _bundle_head(path: Path) -> str:
    try:
        result = subprocess.run(
            ["git", "bundle", "list-heads", str(path)],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        raise InvalidBundleError("Automation bundle could not be validated") from None
    if result.returncode:
        raise InvalidBundleError("Automation bundle could not be validated")
    for line in result.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1] == "HEAD" and COMMIT_RE.fullmatch(parts[0]):
            return parts[0]
    raise InvalidBundleError("Automation bundle has no HEAD commit")


def _write_metadata(path: Path, metadata: dict) -> None:
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        temporary.write_text(
            json.dumps(metadata, sort_keys=True, separators=(",", ":")) + "\n",
            encoding="utf-8",
        )
        temporary.chmod(0o600)
        temporary.replace(path)
    finally:
        if temporary.exists() or temporary.is_symlink():
            temporary.unlink(missing_ok=True)


def collect_bundle(container, root_dir, run, base: str) -> BundleArtifact:
    """Transfer the committed-only bundle and safe metadata into the host run artifact directory."""
    base = validate_base_commit(base)
    run_id = getattr(run, "id", None)
    directory = artifact_directory(root_dir, run_id)
    _safe_directory(directory)
    with tempfile.TemporaryDirectory(prefix="factory-bundle-artifact-") as temp:
        tempdir = Path(temp)
        head_file = tempdir / HEAD_FILENAME
        transfer_artifact(container, HEAD_FILENAME, head_file)
        if head_file.stat().st_size > 128:
            raise MissingCommitError("Automation bundle failed: HEAD commit is unavailable")
        try:
            head = head_file.read_text(encoding="utf-8").strip()
        except (OSError, UnicodeDecodeError):
            raise MissingCommitError("Automation bundle failed: HEAD commit is unavailable") from None
        if len(head) > 64 or not COMMIT_RE.fullmatch(head):
            raise MissingCommitError("Automation bundle failed: HEAD commit is unavailable")
        if head == base:
            raise InvalidBundleError("Automation bundle has no committed changes")
        staged = tempdir / BUNDLE_FILENAME
        transfer_artifact(container, BUNDLE_FILENAME, staged)
        size = staged.stat().st_size
        if size <= 0:
            raise InvalidBundleError("Automation bundle is empty")
        digest = _sha256(staged)
        if _bundle_head(staged) != head:
            raise InvalidBundleError("Automation bundle HEAD does not match its recorded commit")
        bundle_path = directory / BUNDLE_FILENAME
        temporary_bundle = directory / f".{BUNDLE_FILENAME}.{uuid.uuid4().hex}.tmp"
        try:
            shutil.copyfile(staged, temporary_bundle)
            temporary_bundle.chmod(0o600)
            temporary_bundle.replace(bundle_path)
        finally:
            if temporary_bundle.exists() or temporary_bundle.is_symlink():
                temporary_bundle.unlink(missing_ok=True)
        metadata = {
            "schema": 1,
            "run_id": run_id,
            "publication_id": getattr(run, "publication_id", None) or run_id,
            "base_commit": base,
            "head_commit": head,
            "bundle": BUNDLE_FILENAME,
            "size_bytes": size,
            "sha256": digest,
        }
        _write_metadata(directory / METADATA_FILENAME, metadata)
        return BundleArtifact(bundle_path, run_id, base, head, size, digest)


def host_artifact_paths(root_dir, run_id: str) -> tuple[Path, Path, Path]:
    directory = artifact_directory(root_dir, run_id)
    return directory, directory / BUNDLE_FILENAME, directory / METADATA_FILENAME


def load_artifact(root_dir, run_id: str, run, base_commit: str | None = None) -> BundleArtifact | None:
    """Load and validate a preserved host bundle, or return None when none was recorded."""
    directory, bundle_path, metadata_path = host_artifact_paths(root_dir, run_id)
    if not bundle_path.exists() and not metadata_path.exists():
        return None
    if (
        bundle_path.is_symlink()
        or metadata_path.is_symlink()
        or not bundle_path.is_file()
        or not metadata_path.is_file()
    ):
        raise InvalidBundleError("Automation bundle artifact or metadata is unavailable")
    try:
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        raise InvalidBundleError("Automation bundle metadata is invalid") from None
    if not isinstance(metadata, dict):
        raise InvalidBundleError("Automation bundle metadata is invalid")
    bundle_run_id = metadata.get("run_id")
    if bundle_run_id != run_id:
        raise InvalidBundleError("Automation bundle metadata does not match its run identity")
    base = metadata.get("base_commit")
    head = metadata.get("head_commit")
    size = metadata.get("size_bytes")
    digest = metadata.get("sha256")
    if not isinstance(size, int) or not isinstance(digest, str):
        raise InvalidBundleError("Automation bundle metadata is invalid")
    artifact = BundleArtifact(Path(bundle_path), run_id, base, head, size, digest)
    return validate_artifact(artifact, run, base_commit)


def host_artifact_base(root_dir, run_id: str) -> str | None:
    try:
        directory = artifact_directory(root_dir, run_id)
    except InvalidBundleError:
        return None
    metadata_path = directory / METADATA_FILENAME
    if metadata_path.is_symlink() or not metadata_path.is_file():
        return None
    try:
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    if (
        not isinstance(metadata, dict)
        or metadata.get("schema") != 1
        or metadata.get("run_id") != run_id
    ):
        return None
    base = metadata.get("base_commit")
    return base if isinstance(base, str) and COMMIT_RE.fullmatch(base) else None


def host_artifact_reference(root_dir, run_id: str) -> tuple[str | None, str | None]:
    """Return only the recorded bundle path/head for UI and recovery facts; validation happens on use."""
    try:
        directory = artifact_directory(root_dir, run_id)
    except InvalidBundleError:
        return None, None
    bundle_path, metadata_path = directory / BUNDLE_FILENAME, directory / METADATA_FILENAME
    if (
        bundle_path.is_symlink()
        or metadata_path.is_symlink()
        or not bundle_path.is_file()
        or not metadata_path.is_file()
    ):
        return None, None
    try:
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return None, None
    if (
        not isinstance(metadata, dict)
        or metadata.get("schema") != 1
        or metadata.get("run_id") != run_id
        or metadata.get("bundle") != BUNDLE_FILENAME
        or not COMMIT_RE.fullmatch(str(metadata.get("head_commit") or ""))
    ):
        return None, None
    return str(bundle_path), metadata["head_commit"]


def validate_artifact(artifact, run, base_commit: str | None = None) -> BundleArtifact:
    """Reject any publication that is not backed by its validated host-side artifact."""
    if not isinstance(artifact, BundleArtifact):
        raise InvalidBundleError(
            "Host publication requires a validated host-side bundle artifact"
        )
    run_id = getattr(run, "id", None)
    if artifact.run_id != run_id:
        raise InvalidBundleError("Automation bundle does not belong to this run")
    path = Path(artifact.path)
    if (
        path.name != BUNDLE_FILENAME
        or path.parent.name != ARTIFACTS_DIRNAME
        or path.parent.parent.name != run_id
        or path.parent.parent.parent.name != "runs"
        or path.parent.parent.parent.parent.name != "automations"
    ):
        raise InvalidBundleError("Automation bundle is outside the host run artifact directory")
    if not COMMIT_RE.fullmatch(artifact.base_commit or "") or not COMMIT_RE.fullmatch(
        artifact.head_commit or ""
    ):
        raise MissingCommitError("Automation bundle metadata is incomplete")
    if base_commit is not None and artifact.base_commit != base_commit:
        raise InvalidBundleError("Automation bundle base commit does not match this publication")
    if artifact.head_commit == artifact.base_commit:
        raise InvalidBundleError("Automation bundle has no committed changes")
    if path.is_symlink() or not path.is_file():
        raise InvalidBundleError("Automation bundle is unavailable")
    metadata_path = path.parent / METADATA_FILENAME
    if metadata_path.is_symlink() or not metadata_path.is_file():
        raise InvalidBundleError("Automation bundle metadata is unavailable")
    try:
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        raise InvalidBundleError("Automation bundle metadata is invalid") from None
    if not isinstance(metadata, dict):
        raise InvalidBundleError("Automation bundle metadata is invalid")
    size = path.stat().st_size
    if size <= 0 or size != artifact.size_bytes or metadata.get("size_bytes") != size:
        raise InvalidBundleError("Automation bundle size does not match its metadata")
    digest = _sha256(path)
    if digest != artifact.sha256 or metadata.get("sha256") != digest:
        raise InvalidBundleError("Automation bundle hash does not match its metadata")
    expected = {
        "schema": 1,
        "run_id": run_id,
        "publication_id": getattr(run, "publication_id", None) or run_id,
        "base_commit": artifact.base_commit,
        "head_commit": artifact.head_commit,
        "bundle": BUNDLE_FILENAME,
    }
    if any(metadata.get(key) != value for key, value in expected.items()):
        raise InvalidBundleError("Automation bundle metadata does not match this publication")
    return artifact
