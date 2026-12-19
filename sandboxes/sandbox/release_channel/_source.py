"""Verify and extract an Official Release's pinned source archive safely."""

from __future__ import annotations

import hashlib
import io
from pathlib import Path
import tarfile
import zipfile

from ._models import ReleaseIntegrityError, ReleaseUnavailable, ReleaseValidationError, ReleaseSource


def verify_sha256(data: bytes, expected: str) -> None:
    actual = hashlib.sha256(data).hexdigest()
    if actual.lower() != expected.lower():
        raise ReleaseIntegrityError(
            "The Official Release source archive checksum does not match its manifest. The release was not installed."
        )


def cache_archive(cache_dir: Path, source: ReleaseSource, data: bytes) -> Path:
    verify_sha256(data, source.sha256)
    archives = cache_dir / "archives"
    archives.mkdir(parents=True, exist_ok=True)
    target = archives / f"{source.sha256}.archive"
    if not target.is_file() or target.stat().st_size != len(data):
        temp = target.with_suffix(".tmp")
        temp.write_bytes(data)
        temp.chmod(0o600)
        temp.replace(target)
    return target


def archive_bytes(cache_dir: Path, source: ReleaseSource) -> bytes | None:
    target = cache_dir / "archives" / f"{source.sha256}.archive"
    if not target.is_file():
        return None
    data = target.read_bytes()
    if hashlib.sha256(data).hexdigest().lower() != source.sha256:
        target.unlink(missing_ok=True)
        return None
    return data


def _safe_parts(name: str) -> tuple[str, ...]:
    clean = name.replace("\\", "/")
    while clean.startswith("./"):
        clean = clean[2:]
    if clean.startswith("/"):
        raise ReleaseValidationError("The Official Release source archive contains an unsafe path.")
    parts = tuple(part for part in clean.split("/") if part and part != ".")
    if any(part == ".." for part in parts):
        raise ReleaseValidationError("The Official Release source archive contains an unsafe path.")
    return parts


def _strip_single_root(entries: list[tuple[tuple[str, ...], bytes | None, int]]) -> list[tuple[tuple[str, ...], bytes | None, int]]:
    roots = {parts[0] for parts, _payload, _mode in entries if parts}
    if len(roots) != 1:
        return entries
    root = next(iter(roots))
    stripped: list[tuple[tuple[str, ...], bytes | None, int]] = []
    for parts, payload, mode in entries:
        if not parts:
            continue
        if parts[0] != root:
            return entries
        if len(parts) > 1:
            stripped.append((parts[1:], payload, mode))
    return stripped


def extract_archive(data: bytes, destination: Path) -> Path:
    """Extract a tar.gz/tar or zip source archive with no path escapes, links, or absolute names."""
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    written: list[tuple[tuple[str, ...], bytes | None, int]] = []
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:*") as archive:
            for member in archive.getmembers():
                parts = _safe_parts(member.name)
                if member.isdir():
                    if parts:
                        written.append((parts, None, 0o755))
                elif member.isfile():
                    extracted = archive.extractfile(member)
                    if extracted is None:
                        continue
                    written.append((parts, extracted.read(), member.mode & 0o777))
                elif member.issym() or member.islnk():
                    raise ReleaseValidationError(
                        "The Official Release source archive contains a link, which is not allowed."
                    )
    except tarfile.TarError:
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                for info in archive.infolist():
                    parts = _safe_parts(info.filename)
                    raw_mode = (info.external_attr >> 16) & 0xFFFF
                    if raw_mode and (raw_mode & 0o170000) == 0o120000:
                        raise ReleaseValidationError(
                            "The Official Release source archive contains a link, which is not allowed."
                        )
                    if info.is_dir():
                        if parts:
                            written.append((parts, None, 0o755))
                    else:
                        mode = raw_mode & 0o777 or 0o644
                        written.append((parts, archive.read(info), mode))
        except zipfile.BadZipFile:
            raise ReleaseValidationError("The Official Release source archive is not a valid tar or zip file.") from None
    if not written:
        raise ReleaseValidationError("The Official Release source archive is empty.")
    entries = _strip_single_root(written)
    for parts, payload, mode in entries:
        target = destination.joinpath(*parts)
        if payload is None:
            target.mkdir(parents=True, exist_ok=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(payload)
            target.chmod(mode & 0o777 or 0o644)
    return destination


def fetch_source_bytes(fetch, source: ReleaseSource, cache_dir: Path) -> bytes:
    from ._source import archive_bytes

    cached = archive_bytes(cache_dir, source)
    if cached is not None:
        return cached
    try:
        data = fetch(source.url, max_bytes=512 * 1024 * 1024)
    except Exception as exc:  # noqa: BLE001
        raise ReleaseUnavailable(f"The Official Release source archive could not be downloaded: {exc}") from None
    if not isinstance(data, (bytes, bytearray)):
        raise ReleaseUnavailable("The Official Release source download returned no bytes.")
    return bytes(data)
