"""The Factory Backend exports a release from an uploaded archive of its pinned commit, with no repository (ADR 0203; #782)."""

from __future__ import annotations

import gzip
import io
import itertools
import os
import subprocess
import tarfile
import threading
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from sandbox.vercel import _source_store
from sandbox.vercel._errors import VercelError
from sandbox.vercel._routes import create_router
from sandbox.vercel._source_store import SourceArchiveStore, release_exporter

pytestmark = pytest.mark.slow_sandbox

COMMIT = "c" * 40
OTHER = "d" * 40


def _tar(members=(), *, commit: str | None = COMMIT) -> bytes:
    """A plain tar that names ``commit`` in git's global pax header, as ``git archive`` writes it."""
    buffer = io.BytesIO()
    pax = {"comment": commit} if commit else None
    with tarfile.open(fileobj=buffer, mode="w", format=tarfile.PAX_FORMAT, pax_headers=pax) as archive:
        for info, payload in members:
            archive.addfile(info, io.BytesIO(payload) if payload is not None else None)
    return buffer.getvalue()


def _file(name: str, data: bytes = b"tracked\n"):
    info = tarfile.TarInfo(name)
    info.size = len(data)
    return info, data


def _entry(name: str, kind: bytes, linkname: str = ""):
    info = tarfile.TarInfo(name)
    info.type = kind
    info.linkname = linkname
    return info, None


@pytest.fixture
def repository(tmp_path) -> tuple[Path, str]:
    """A real repository: two tracked files, a tracked symlink, and an untracked secret that must never export."""
    env = {
        "PATH": os.environ.get("PATH", ""),
        "HOME": str(tmp_path),
        "GIT_CONFIG_GLOBAL": str(tmp_path / "gitconfig"),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@example.test",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@example.test",
    }
    root = tmp_path / "repository"
    (root / "pkg").mkdir(parents=True)
    (root / "tracked.txt").write_text("tracked\n", encoding="utf-8")
    (root / "pkg" / "inner.txt").write_text("inner\n", encoding="utf-8")
    os.symlink("tracked.txt", root / "alias.txt")
    (root / ".env").write_text("SECRET=not-tracked\n", encoding="utf-8")
    for args in (["init", "-q", "-b", "main"], ["add", "tracked.txt", "pkg", "alias.txt"], ["commit", "-q", "-m", "one"]):
        subprocess.run(["git", *args], cwd=root, env=env, check=True, capture_output=True)
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, env=env, check=True, capture_output=True, text=True)
    return root, head.stdout.strip()


def _git_archive(root: Path, commit: str) -> bytes:
    return subprocess.run(
        ["git", "-C", str(root), "archive", "--format=tar", commit], check=True, capture_output=True,
    ).stdout


def test_an_upload_of_the_matching_commit_is_accepted_and_staged(tmp_path, repository):
    root, commit = repository
    store = SourceArchiveStore(tmp_path / "staged")
    data = _git_archive(root, commit)

    record = store.stage(commit, data)

    assert record["commit"] == commit
    assert record["bytes"] == len(data)
    assert (store.directory / f"{commit}.tar").is_file()


def test_an_archive_of_another_commit_is_refused_before_anything_is_staged(tmp_path):
    store = SourceArchiveStore(tmp_path / "staged")

    with pytest.raises(VercelError, match="not a tar of commit") as refused:
        store.stage(OTHER, _tar([_file("tracked.txt")], commit=COMMIT))

    assert refused.value.status == 422
    assert not store.directory.exists() or not list(store.directory.glob("*.tar"))


def test_an_archive_without_a_git_commit_header_is_refused(tmp_path):
    store = SourceArchiveStore(tmp_path / "staged")

    with pytest.raises(VercelError, match="header is none") as refused:
        store.stage(COMMIT, _tar([_file("tracked.txt")], commit=None))

    assert refused.value.status == 422


GZIPPED_TAR = gzip.compress(_tar([_file("tracked.txt")]))


@pytest.mark.parametrize("payload", [b"not a tar at all", GZIPPED_TAR], ids=["garbage", "gzip"])
def test_a_compressed_or_unreadable_upload_is_refused(tmp_path, payload):
    store = SourceArchiveStore(tmp_path / "staged")

    with pytest.raises(VercelError, match="plain") as refused:
        store.stage(COMMIT, payload)

    assert refused.value.status == 422


def test_an_empty_or_oversized_upload_is_refused(tmp_path, monkeypatch):
    store = SourceArchiveStore(tmp_path / "staged")
    with pytest.raises(VercelError, match="empty") as empty:
        store.stage(COMMIT, b"")
    assert empty.value.status == 400

    monkeypatch.setattr(_source_store, "MAX_ARCHIVE_BYTES", 64)
    with pytest.raises(VercelError, match="larger than") as oversized:
        store.stage(COMMIT, _tar([_file("tracked.txt", b"x" * 512)]))
    assert oversized.value.status == 413


def test_an_upload_must_name_a_full_commit(tmp_path):
    store = SourceArchiveStore(tmp_path / "staged")

    with pytest.raises(VercelError, match="40-character commit") as short:
        store.stage("main", _tar([_file("tracked.txt")]))
    assert short.value.status == 400
    with pytest.raises(VercelError, match="40-character commit"):
        store.export("main", tmp_path / "export")


@pytest.mark.parametrize("name", ["../escape.txt", "/absolute.txt", "C:/drive.txt", "pkg/../../escape.txt"])
def test_a_member_that_is_absolute_or_leaves_the_directory_is_refused(tmp_path, name):
    store = SourceArchiveStore(tmp_path / "staged")

    with pytest.raises(VercelError, match="absolute or leaves the release directory") as refused:
        store.stage(COMMIT, _tar([_file(name)]))

    assert refused.value.status == 422
    assert not (tmp_path / "escape.txt").exists()


@pytest.mark.parametrize("kind", [tarfile.CHRTYPE, tarfile.LNKTYPE], ids=["device", "hard-link"])
def test_a_device_or_hard_link_entry_is_refused(tmp_path, kind):
    store = SourceArchiveStore(tmp_path / "staged")

    with pytest.raises(VercelError, match="not a file, folder, or symbolic link") as refused:
        store.stage(COMMIT, _tar([_entry("odd", kind, "tracked.txt")]))

    assert refused.value.status == 422


def test_a_symbolic_link_that_leaves_the_release_is_refused_before_it_is_staged(tmp_path):
    store = SourceArchiveStore(tmp_path / "staged")
    members = [_entry("escape", tarfile.SYMTYPE, "../../../outside"), _file("escape/pwned.txt")]

    with pytest.raises(VercelError, match="link that leaves the release directory") as refused:
        store.stage(COMMIT, _tar(members))

    assert refused.value.status == 422
    assert not store.directory.exists() or not list(store.directory.glob("*.tar"))


def test_the_factory_backend_exports_the_release_from_the_upload_with_no_repository(
    tmp_path, repository, monkeypatch,
):
    root, commit = repository
    store = SourceArchiveStore(tmp_path / "staged")
    store.stage(commit, _git_archive(root, commit))
    # The Factory Backend's /app is not a checkout: a release must not look up the commit in a repository.
    monkeypatch.setattr(_source_store, "export_commit", lambda *_a: pytest.fail("no repository lookup"))
    app_root = tmp_path / "app"
    app_root.mkdir()
    destination = tmp_path / "export"

    release_exporter(app_root, {}, store)(commit, destination)

    assert (destination / "tracked.txt").read_text(encoding="utf-8") == "tracked\n"
    assert (destination / "pkg" / "inner.txt").is_file()
    assert (destination / "alias.txt").is_symlink()
    assert not (destination / ".git").exists()
    assert not (destination / ".env").exists()


def test_an_upload_is_consumed_by_one_release(tmp_path, repository):
    root, commit = repository
    store = SourceArchiveStore(tmp_path / "staged")
    store.stage(commit, _git_archive(root, commit))

    assert store.export(commit, tmp_path / "first") is True
    assert store.export(commit, tmp_path / "second") is False


def test_a_same_commit_upload_replaces_only_its_own_waiting_archive(tmp_path):
    store = SourceArchiveStore(tmp_path / "staged")
    store.stage(COMMIT, _tar([_file("tracked.txt", b"first\n")]))
    store.stage(OTHER, _tar([_file("tracked.txt", b"other\n")], commit=OTHER))
    replacement = _tar([_file("tracked.txt", b"second\n")])

    store.stage(COMMIT, replacement)

    assert sorted(path.name for path in store.directory.glob("*.tar")) == [f"{COMMIT}.tar", f"{OTHER}.tar"]
    assert (store.directory / f"{COMMIT}.tar").read_bytes() == replacement


# Five commits against a cap of four. Their names do not sort in stage order, so eviction must follow stage time.
STAGED_ORDER = ["9" * 40, "1" * 40, "5" * 40, "3" * 40, "7" * 40]


def _store_with_ticks(directory: Path) -> SourceArchiveStore:
    ticks = itertools.count(1)
    return SourceArchiveStore(directory, clock=lambda: next(ticks))


def test_waiting_archives_are_capped_and_the_oldest_staged_is_evicted_first(tmp_path):
    store = _store_with_ticks(tmp_path / "staged")

    for commit in STAGED_ORDER:
        store.stage(commit, _tar([_file("tracked.txt")], commit=commit))

    assert sorted(path.name for path in store.directory.glob("*.tar")) == sorted(
        f"{commit}.tar" for commit in STAGED_ORDER[1:]
    )


def test_an_evicted_commit_is_refused_with_the_upload_message(tmp_path):
    store = _store_with_ticks(tmp_path / "staged")
    for commit in STAGED_ORDER:
        store.stage(commit, _tar([_file("tracked.txt")], commit=commit))
    app_root = tmp_path / "app"
    app_root.mkdir()
    evicted = STAGED_ORDER[0]

    with pytest.raises(VercelError, match=f"/api/vercel/source/{evicted}") as refused:
        release_exporter(app_root, {}, store)(evicted, tmp_path / "export")

    assert refused.value.status == 409


def test_two_uploads_for_different_commits_at_once_both_stay_waiting(tmp_path):
    store = SourceArchiveStore(tmp_path / "staged")
    start = threading.Barrier(2)
    failures: list[Exception] = []

    def upload(commit: str) -> None:
        try:
            start.wait(timeout=10)
            store.stage(commit, _tar([_file("tracked.txt")], commit=commit))
        except Exception as exc:  # noqa: BLE001 - the assertion below reports it
            failures.append(exc)

    uploads = [threading.Thread(target=upload, args=(commit,)) for commit in (COMMIT, OTHER)]
    for thread in uploads:
        thread.start()
    for thread in uploads:
        thread.join(timeout=30)

    assert failures == []
    assert sorted(path.name for path in store.directory.glob("*.tar")) == [f"{COMMIT}.tar", f"{OTHER}.tar"]


def test_an_upload_waits_while_the_directory_lock_is_held(tmp_path):
    store = SourceArchiveStore(tmp_path / "staged")
    store.stage(COMMIT, _tar([_file("tracked.txt")]))
    upload = threading.Thread(target=store.stage, args=(OTHER, _tar([_file("tracked.txt")], commit=OTHER)))

    with _source_store._locked(store.directory):
        upload.start()
        upload.join(timeout=0.2)
        # Stage and export share one directory lock, so an upload cannot publish or evict while an export holds it.
        assert upload.is_alive()
    upload.join(timeout=30)

    assert not upload.is_alive()
    assert sorted(path.name for path in store.directory.glob("*.tar")) == [f"{COMMIT}.tar", f"{OTHER}.tar"]


def test_an_archive_claimed_by_an_export_survives_later_stages(tmp_path, monkeypatch):
    store = SourceArchiveStore(tmp_path / "staged")
    store.stage(COMMIT, _tar([_file("tracked.txt")]))
    extracting = threading.Event()
    proceed = threading.Event()
    real_export = _source_store.export_archive

    def paused_export(source, commit, destination):
        extracting.set()
        proceed.wait(timeout=10)
        return real_export(source, commit, destination)

    monkeypatch.setattr(_source_store, "export_archive", paused_export)
    outcome: dict[str, object] = {}

    def release() -> None:
        try:
            outcome["exported"] = store.export(COMMIT, tmp_path / "release")
        except Exception as exc:  # noqa: BLE001 - the assertion below reports it
            outcome["error"] = exc

    exporter = threading.Thread(target=release)
    exporter.start()
    try:
        assert extracting.wait(timeout=10)
        # The export has claimed its archive, so five later uploads evict the oldest waiting archive, never it.
        for commit in STAGED_ORDER:
            store.stage(commit, _tar([_file("tracked.txt")], commit=commit))
    finally:
        proceed.set()
        exporter.join(timeout=30)

    assert outcome == {"exported": True}
    assert (tmp_path / "release" / "tracked.txt").read_text(encoding="utf-8") == "tracked\n"


def test_a_release_without_an_upload_is_refused_and_names_the_upload(tmp_path):
    store = SourceArchiveStore(tmp_path / "staged")
    app_root = tmp_path / "app"
    app_root.mkdir()

    with pytest.raises(VercelError, match=f"/api/vercel/source/{COMMIT}") as refused:
        release_exporter(app_root, {"GH_TOKEN": "unused", "GH_ORG_NAME": "unused"}, store)(COMMIT, tmp_path / "x")

    assert refused.value.status == 409


def _client(sources):
    app = FastAPI()
    app.include_router(create_router(None, sources=sources))
    return TestClient(app)


def test_the_upload_route_accepts_the_matching_commit(tmp_path, repository):
    root, commit = repository
    client = _client(SourceArchiveStore(tmp_path / "staged"))

    response = client.put(
        f"/api/vercel/source/{commit}", content=_git_archive(root, commit),
        headers={"Content-Type": "application/x-tar"},
    )

    assert response.status_code == 200
    assert response.json()["commit"] == commit


def test_the_upload_route_refuses_another_commit_and_a_short_commit(tmp_path):
    client = _client(SourceArchiveStore(tmp_path / "staged"))
    data = _tar([_file("tracked.txt")], commit=COMMIT)

    mismatch = client.put(f"/api/vercel/source/{OTHER}", content=data)
    short = client.put("/api/vercel/source/main", content=data)

    assert mismatch.status_code == 422
    assert "not a tar of commit" in mismatch.json()["detail"]
    assert short.status_code == 400


def test_the_upload_route_refuses_a_body_over_the_limit_while_it_streams(tmp_path, monkeypatch):
    monkeypatch.setattr(_source_store, "MAX_ARCHIVE_BYTES", 128)
    client = _client(SourceArchiveStore(tmp_path / "staged"))

    response = client.put(f"/api/vercel/source/{COMMIT}", content=b"x" * 4096)

    assert response.status_code == 413


def test_the_upload_route_is_unavailable_without_a_store():
    response = _client(None).put(f"/api/vercel/source/{COMMIT}", content=b"x")

    assert response.status_code == 503
