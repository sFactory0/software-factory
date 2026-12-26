"""Stage the source archives that releases export, and export each release from its own archive (ADR 0203; #782).

A caller uploads the archive of one pinned commit to ``PUT /api/vercel/source/{commit}``, and the Core Deployment Stack
stages its own before it submits (#904). The archive is verified before it is written, and the release for its commit
consumes it. Archives of different commits wait side by side, up to ``MAX_WAITING_ARCHIVES`` (#934). The store is a
private directory in this Factory Backend's container. It never reaches Vercel or GitHub.
"""

from __future__ import annotations

import fcntl
import hashlib
import os
import tempfile
import time
import uuid
from collections.abc import AsyncIterable, Callable, Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from sandbox.vercel._errors import VercelError
from sandbox.vercel._source import export_commit, export_github_commit
from sandbox.vercel._source_archive import MAX_ARCHIVE_BYTES, export_archive, require_commit, verify_archive

MAX_WAITING_ARCHIVES = 4


class SourceArchiveStore:
    """Holds the archives waiting for releases. A same-commit upload replaces that commit's waiting archive, and past
    ``MAX_WAITING_ARCHIVES`` the oldest waiting archive is evicted (#934)."""

    def __init__(self, directory: Path | None = None, *, clock: Callable[[], int] = time.time_ns):
        self.directory = Path(directory) if directory is not None else Path(tempfile.gettempdir()) / "factory-vercel-source"
        self._clock = clock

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
        # A unique temporary name lets two uploads write at once; the replace under the lock is the only publish.
        descriptor, temporary = tempfile.mkstemp(dir=self.directory, prefix=f".{clean}.", suffix=".tmp")
        path = self._path(clean)
        try:
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(data)
            stamp = self._clock()
            os.utime(temporary, ns=(stamp, stamp))
            with _locked(self.directory):
                os.replace(temporary, path)
                self._evict(keep=path)
        except BaseException:
            Path(temporary).unlink(missing_ok=True)
            raise
        return {"commit": clean, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}

    def export(self, commit: str, destination: Path) -> bool:
        """Claim the archive waiting for ``commit``, extract it and consume it. False when none is waiting for it."""
        clean = require_commit(commit)
        path = self._path(clean)
        with _locked(self.directory):
            if not path.is_file():
                return False
            # Renaming the archive out of the waiting names claims it: no later stage can evict it mid-release (#934).
            claimed = path.with_name(f"{clean}.{uuid.uuid4().hex}.claimed")
            os.replace(path, claimed)
        try:
            export_archive(claimed, commit, destination)
        finally:
            claimed.unlink(missing_ok=True)
        return True

    def _path(self, commit: str) -> Path:
        return self.directory / f"{commit}.tar"

    def _evict(self, *, keep: Path) -> None:
        """Drop the oldest waiting archives past the cap. The archive just staged is never the one dropped (#934)."""
        waiting = list(self.directory.glob("*.tar"))
        others = sorted((path for path in waiting if path != keep), key=_staged_order)
        for path in others[: max(0, len(waiting) - MAX_WAITING_ARCHIVES)]:
            path.unlink(missing_ok=True)


def _staged_order(path: Path) -> tuple[int, str]:
    return path.stat().st_mtime_ns, path.name


@contextmanager
def _locked(directory: Path) -> Iterator[None]:
    """One flock per store directory, so every store instance on that directory takes stage and export turns (#934)."""
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (directory / ".lock").open("a") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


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
    """Export one release's source: the archive staged for its commit, else a local checkout that holds the commit.

    The Factory Backend (``sources`` set) never reads GitHub, so a release without a staged archive is refused. The host
    CLI has no upload store and keeps its fallback: a commit missing from its checkout is fetched from the Official
    Release or GitHub, as before (ADR 0203). Its GitHub fallback is needed only there, for `infra dashboards --deploy
    --commit` run from a checkout that lacks the commit.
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
