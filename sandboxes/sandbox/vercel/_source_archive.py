"""The source archive a dashboard release exports: a plain tar of exactly one commit (ADR 0203; issue #782).

The Factory Backend holds no repository, so it cannot run ``git archive``. The caller uploads the tar of the pinned
commit instead. ``git archive`` writes the commit id into the tar's global pax header, the identity
``git get-tar-commit-id`` reads, so a tar that is not that commit is refused before anything is extracted. Extraction
uses tarfile's ``data`` filter, which keeps every member and link inside the destination.
"""

from __future__ import annotations

import io
import re
import tarfile
import tempfile
from pathlib import Path

from sandbox.vercel._service import VercelError

MAX_ARCHIVE_BYTES = 128 * 1024 * 1024
_COMMIT = re.compile(r"^[0-9a-f]{40}$")
_DRIVE = re.compile(r"^[A-Za-z]:")


def require_commit(commit: str | None) -> str:
    if not _COMMIT.fullmatch(commit or ""):
        raise VercelError("A full 40-character commit is required for a dashboard release.", status=400)
    return commit or ""


def pack_tree(root: Path, commit: str) -> bytes:
    """Repack an extracted Official Release source tree as a plain tar that names ``commit``.

    The tree was verified against the release manifest that names the commit, and an Official Release host has no Git
    history to run ``git archive`` with, so the commit is written into the same global pax header git uses.
    """
    buffer = io.BytesIO()
    pax = {"comment": require_commit(commit)}
    with tarfile.open(fileobj=buffer, mode="w", format=tarfile.PAX_FORMAT, pax_headers=pax) as archive:
        for path in sorted(root.rglob("*")):
            archive.add(path, arcname=path.relative_to(root).as_posix(), recursive=False)
    return buffer.getvalue()


def verify_archive(source: bytes | Path, commit: str) -> None:
    """Refuse anything that is not a plain tar of ``commit``, including a link that would leave its directory.

    The archive is extracted into a scratch directory first, so a bad upload is refused when it arrives, not at release.
    """
    with tempfile.TemporaryDirectory(prefix="factory-source-check-") as scratch:
        export_archive(source, require_commit(commit), Path(scratch) / "tree")


def export_archive(source: bytes | Path, commit: str, destination: Path) -> None:
    """Extract one verified archive of ``commit`` into an empty directory.

    A refused archive is refused before its first member is written. Once extraction starts, the destination is a
    temporary directory that the caller discards on failure.
    """
    require_commit(commit)
    destination.mkdir(parents=True, exist_ok=True)
    if any(destination.iterdir()):
        raise VercelError("The dashboard source directory must be empty before the archive is exported.", status=500)
    with _open(source) as archive:
        check_archive(archive, commit)
        try:
            archive.extractall(destination, filter="data")
        except tarfile.FilterError:
            raise VercelError(
                "The source archive has a link that leaves the release directory.", status=422,
            ) from None
        except (tarfile.TarError, OSError) as exc:
            raise VercelError(
                f"The source archive could not be extracted ({exc.__class__.__name__}).", status=422,
            ) from None


def check_archive(archive: tarfile.TarFile, commit: str) -> None:
    """Check the commit header first, so a foreign archive is refused without reading its members."""
    named = (archive.pax_headers or {}).get("comment")
    if named != commit:
        found = str(named or "none")[:40]
        raise VercelError(
            f"The source archive is not a tar of commit {commit}; its git commit header is {found}.", status=422,
        )
    try:
        members = archive.getmembers()
    except tarfile.TarError:
        raise VercelError("The source archive is not a readable tar file.", status=422) from None
    for member in members:
        if not _safe_name(member.name):
            raise VercelError(
                "The source archive has a path that is absolute or leaves the release directory.", status=422,
            )
        if not (member.isreg() or member.isdir() or member.issym()):
            raise VercelError(
                "The source archive has an entry that is not a file, folder, or symbolic link.", status=422,
            )


def _safe_name(name: str) -> bool:
    text = name.replace("\\", "/")
    if text.startswith("/") or _DRIVE.match(text):
        return False
    return ".." not in text.split("/")


def _open(source: bytes | Path) -> tarfile.TarFile:
    try:
        if isinstance(source, bytes):
            return tarfile.open(fileobj=io.BytesIO(source), mode="r:")
        return tarfile.open(source, mode="r:")
    except (tarfile.TarError, OSError):
        raise VercelError("The source archive is not a plain (uncompressed) tar file.", status=422) from None
