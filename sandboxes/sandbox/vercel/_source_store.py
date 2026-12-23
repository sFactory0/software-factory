"""Stage one uploaded source archive for a release, and export the release from it (ADR 0203; issue #782).

The caller uploads the archive of one pinned commit to ``PUT /api/vercel/source/{commit}``. The archive is verified
before it is written, and the release that follows consumes it, so each release needs its own upload. The store is a
private directory in this Factory Backend's container. It never reaches Vercel or GitHub.
"""

from __future__ import annotations

import hashlib
import os
import tempfile
from collections.abc import AsyncIterable, Callable, Mapping
from pathlib import Path
from typing import Any

from sandbox.vercel._errors import VercelError
from sandbox.vercel._source import export_commit, export_github_commit
from sandbox.vercel._source_archive import MAX_ARCHIVE_BYTES, export_archive, require_commit, verify_archive


class SourceArchiveStore:
    """Holds the one archive waiting for a release. A new upload replaces any archive still waiting."""

    def __init__(self, directory: Path | None = None):
        self.directory = Path(directory) if directory is not None else Path(tempfile.gettempdir()) / "factory-vercel-source"

    def stage(self, commit: str, data: bytes) -> dict[str, Any]:
        clean = require_commit(commit)
        if not data:
            raise VercelError("The source archive is empty.", status=400)
        if len(data) > MAX_ARCHIVE_BYTES:
            raise VercelError(
                f"The source archive is larger than {MAX_ARCHIVE_BYTES // (1024 * 1024)} MiB.", status=413,
            )
        verify_archive(data, clean)
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        temporary = self.directory / f".{clean}.{os.getpid()}.tmp"
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
        for waiting in self.directory.glob("*.tar"):
            waiting.unlink(missing_ok=True)
        temporary.replace(self._path(clean))
        return {"commit": clean, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}

    def export(self, commit: str, destination: Path) -> bool:
        """Extract the archive waiting for ``commit`` and consume it. False when none is waiting for that commit."""
        path = self._path(require_commit(commit))
        if not path.is_file():
            return False
        try:
            export_archive(path, commit, destination)
        finally:
            path.unlink(missing_ok=True)
        return True

    def _path(self, commit: str) -> Path:
        return self.directory / f"{commit}.tar"


async def read_upload(chunks: AsyncIterable[bytes]) -> bytes:
    """Read one upload, refusing it as soon as it passes the archive limit."""
    parts: list[bytes] = []
    total = 0
    async for chunk in chunks:
        total += len(chunk)
        if total > MAX_ARCHIVE_BYTES:
            raise VercelError(
                f"The source archive is larger than {MAX_ARCHIVE_BYTES // (1024 * 1024)} MiB.", status=413,
            )
        parts.append(chunk)
    return b"".join(parts)


def release_exporter(
    root: Path, env: Mapping[str, str], sources: SourceArchiveStore | None,
) -> Callable[[str, Path], None]:
    """Export one release's source: the archive the caller uploaded, else a local checkout that holds the commit.

    The Factory Backend (``sources`` set) never reads GitHub, so a release without an upload is refused. The host CLI
    has no upload store and keeps its fallback: a commit missing from its checkout is fetched from the Official Release
    or GitHub, as before (ADR 0203). Its GitHub fallback is needed only there, for `infra dashboards --deploy --commit`
    run from a checkout that lacks the commit.
    """
    def export(commit: str, destination: Path) -> None:
        if sources is not None and sources.export(commit, destination):
            return
        try:
            export_commit(root, commit, destination)
            return
        except VercelError as exc:
            if exc.status != 404:
                raise
        if sources is not None:
            raise VercelError(
                f"No source archive for {commit} was uploaded. Upload the pinned commit's archive to "
                f"/api/vercel/source/{commit}, then retry the release.",
                status=409,
            )
        _fetch_commit(commit, destination, env)

    return export


def _fetch_commit(commit: str, destination: Path, env: Mapping[str, str]) -> None:
    from sandbox.release_channel import official_release_mode, release_channel

    if official_release_mode(env):
        channel = release_channel(env)
        release = channel.resolve(commit=commit, verify_images=False, current_version=None)
        channel.fetch_source(release, destination)
        return
    token = (env.get("GH_TOKEN") or "").strip()
    org = (env.get("GH_ORG_NAME") or "").strip()
    if not token or not org:
        raise VercelError(
            f"Commit {commit} is not available in this checkout; fetch it, then retry the release.", status=404,
        )
    export_github_commit(commit, destination, token=token, org=org)
