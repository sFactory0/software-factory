"""Tests for Factory Host T3 usage storage, scoped auth, maintenance admission, and backups."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
from pathlib import Path
import sqlite3
import tarfile
import time
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient
import pytest

from sandbox.apps._store import FactoryStateStore, set_default_store
from sandbox.host_api import grant_secret, mint_grant
from sandbox.state_cli import main as state_main
from sandbox.t3_usage import (
    T3UsageStore,
    decode_usage_token,
    make_writer_id,
    t3_usage_secret,
    usage_token,
    validate_writer_id,
)
from sandbox.t3_usage._cli import main as t3_usage_cli_main
from sandbox.t3_usage._tokens import mint_launch_usage_env
from sandbox.web import create_app

pytestmark = pytest.mark.slow_sandbox


def _make_sqlite_bytes(tables_sql: list[str]) -> bytes:
    import tempfile

    with tempfile.NamedTemporaryFile(suffix=".db") as tmp:
        conn = sqlite3.connect(tmp.name)
        try:
            for stmt in tables_sql:
                conn.execute(stmt)
            conn.commit()
        finally:
            conn.close()
        return Path(tmp.name).read_bytes()


def _basic_headers(user: str = "operator", password: str = "secret-pw") -> dict[str, str]:
    token = base64.b64encode(f"{user}:{password}".encode()).decode("ascii")
    return {"Authorization": f"Basic {token}"}


@pytest.fixture
def host_env(tmp_path, monkeypatch):
    monkeypatch.setenv("FACTORY_BACKEND_LOCAL", "1")
    monkeypatch.setenv("FACTORY_MAINTENANCE_TRACKING", "1")
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "secret-pw")
    monkeypatch.setenv("T3_USAGE_SECRET", "host-signing-secret-xyz")
    store = FactoryStateStore(tmp_path)
    set_default_store(store)
    yield store
    set_default_store(None)


def test_tokens_scope_verify_and_reject_invalid_endpoints_or_secrets(tmp_path, monkeypatch):
    monkeypatch.setenv("FACTORY_BACKEND_LOCAL", "1")
    store = FactoryStateStore(tmp_path)
    set_default_store(store)

    secret = t3_usage_secret()
    assert len(secret) >= 43

    writer = make_writer_id("mybox/1")
    assert validate_writer_id(writer) == writer

    # Non-HTTPS non-loopback rejected cleanly.
    assert usage_token("http://remote.example", secret, writer) == {}
    assert usage_token("https://factory.example", "", writer) == {}

    loopback = usage_token("http://127.0.0.1:8000", secret, writer, ttl=60)
    assert loopback["T3_USAGE_URL"] == "http://127.0.0.1:8000/api/t3-usage"
    assert decode_usage_token(loopback["T3_USAGE_TOKEN"], secret) == writer

    https_creds = usage_token("https://factory.example", secret, writer, ttl=60)
    assert decode_usage_token(https_creds["T3_USAGE_TOKEN"], secret) == writer

    with pytest.raises(ValueError):
        decode_usage_token(https_creds["T3_USAGE_TOKEN"], "wrong-secret")

    expired = usage_token("https://factory.example", secret, writer, ttl=-5)
    with pytest.raises(ValueError):
        decode_usage_token(expired["T3_USAGE_TOKEN"], secret)


def test_mint_launch_usage_env_supports_host_secret_and_basic_auth_endpoint(monkeypatch):
    creds = mint_launch_usage_env(
        {"APPS_BASE_DOMAIN": "example.com", "T3_USAGE_SECRET": "sec-abc"},
        "alpha-1",
    )
    assert creds["T3_USAGE_URL"] == "https://api.example.com/api/t3-usage"
    assert decode_usage_token(creds["T3_USAGE_TOKEN"], "sec-abc") == creds["T3_USAGE_WRITER_ID"]

    # Off-host Basic auth minting over injected urlopen mock.
    monkeypatch.delenv("FACTORY_BACKEND_LOCAL", raising=False)
    payload_bytes = json.dumps({
        "T3_USAGE_URL": "https://example.com/api/t3-usage",
        "T3_USAGE_TOKEN": "tok.sig",
        "T3_USAGE_WRITER_ID": "alpha-1-deadbeef",
    }).encode()

    class _FakeResp:
        def read(self) -> bytes:
            return payload_bytes

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

    with patch("urllib.request.urlopen", return_value=_FakeResp()):
        remote = mint_launch_usage_env(
            {"APPS_BASE_DOMAIN": "example.com", "WEB_UI_USERNAME": "op", "WEB_UI_PASSWORD": "pw"},
            "alpha-1",
        )
    assert remote["T3_USAGE_TOKEN"] == "tok.sig"


def test_routes_enforce_bearer_auth_writer_isolation_slim_tables_and_mtime(host_env):
    with TestClient(create_app()) as client:
        # Anonymous and Basic Auth are rejected on Bearer usage routes.
        assert client.get("/api/t3-usage/manifest").status_code == 401
        assert client.get("/api/t3-usage/manifest", headers=_basic_headers()).status_code == 401

        # Mint two independent writer tokens via management Basic Auth endpoint.
        res_a = client.post(
            "/api/t3-usage/tokens",
            json={"sandbox_name": "box-a", "endpoint": "https://factory.example"},
            headers=_basic_headers(),
        )
        res_b = client.post(
            "/api/t3-usage/tokens",
            json={"sandbox_name": "box-b", "endpoint": "https://factory.example"},
            headers=_basic_headers(),
        )
        assert res_a.status_code == 200 and res_b.status_code == 200
        tok_a, writer_a = res_a.json()["T3_USAGE_TOKEN"], res_a.json()["T3_USAGE_WRITER_ID"]
        tok_b, writer_b = res_b.json()["T3_USAGE_TOKEN"], res_b.json()["T3_USAGE_WRITER_ID"]
        assert writer_a != writer_b

        hdr_a = {"Authorization": f"Bearer {tok_a}"}
        hdr_b = {"Authorization": f"Bearer {tok_b}"}

        # Management routes reject Bearer tokens.
        assert client.get("/api/t3-usage/status", headers=hdr_a).status_code == 401
        assert client.post("/api/t3-usage/compact", headers=hdr_a).status_code == 401
        assert client.get("/api/usage/report", headers=hdr_a).status_code == 401

        # The dashboard report route uses the shared store and starts with no cached report.
        empty_report = client.get("/api/usage/report", headers=_basic_headers())
        assert empty_report.status_code == 200
        assert empty_report.json() == {"report": None}

        # Writer A may write its own delta, opencode DB, rates, and slim conversation DB.
        delta_bytes = json.dumps({"version": 17, "files": {}, "models": [], "sessions": []}).encode()
        delta_sha = hashlib.sha256(delta_bytes).hexdigest()
        put_delta = client.put(
            f"/api/t3-usage/files/cache/deltas/{writer_a}.json",
            content=delta_bytes,
            headers={**hdr_a, "X-Sha256": delta_sha},
        )
        assert put_delta.status_code == 200 and put_delta.json()["updated"] is True

        # Idempotent re-upload reports updated=False.
        put_again = client.put(
            f"/api/t3-usage/files/cache/deltas/{writer_a}.json",
            content=delta_bytes,
            headers={**hdr_a, "X-Sha256": delta_sha},
        )
        assert put_again.status_code == 200 and put_again.json()["updated"] is False

        # Cross-writer, base cache, and layout marker overwrites are forbidden (403).
        assert client.put(
            f"/api/t3-usage/files/cache/deltas/{writer_b}.json", content=delta_bytes, headers=hdr_a
        ).status_code == 403
        assert client.put(
            "/api/t3-usage/files/opencode/opencode-other.db", content=_make_sqlite_bytes(["create table s (id text)"]), headers=hdr_a
        ).status_code == 403
        assert client.put(
            "/api/t3-usage/files/cache/usage-scan-cache-v17.json", content=delta_bytes, headers=hdr_a
        ).status_code == 403
        assert client.put(
            "/api/t3-usage/files/.usage-layout", content=b"records-1\n", headers=hdr_a
        ).status_code == 403

        # Non-slim Antigravity tables rejected with 403.
        raw_conv = _make_sqlite_bytes([
            "create table steps (idx int, metadata blob)",
            "create table conversation_blobs (body text)",
        ])
        assert client.put("/api/t3-usage/files/conversations/raw.db", content=raw_conv, headers=hdr_a).status_code == 403

        # Invalid SQLite or wrong sha256 rejected with 400.
        slim_v2 = _make_sqlite_bytes(["create table steps (idx int, metadata blob)", "insert into steps values (2, x'')"])
        assert client.put("/api/t3-usage/files/conversations/c1.db", content=b"not-sqlite", headers=hdr_a).status_code == 400
        assert client.put(
            "/api/t3-usage/files/conversations/c1.db", content=slim_v2, headers={**hdr_a, "X-Sha256": "0" * 64}
        ).status_code == 400

        # Mtime ordering prevents an older copy from clobbering a newer conversation DB.
        slim_v1 = _make_sqlite_bytes(["create table steps (idx int, metadata blob)", "insert into steps values (1, x'')"])
        assert client.put(
            "/api/t3-usage/files/conversations/c1.db", content=slim_v2, headers={**hdr_a, "X-Mtime-Ns": "2000000000"}
        ).status_code == 200
        stale_put = client.put(
            "/api/t3-usage/files/conversations/c1.db", content=slim_v1, headers={**hdr_b, "X-Mtime-Ns": "1000000000"}
        )
        assert stale_put.status_code == 200 and stale_put.json()["reason"] == "stale-mtime"
        assert client.get("/api/t3-usage/files/conversations/c1.db", headers=hdr_b).content == slim_v2

        # Compact & prune work via management Basic Auth.
        oc_db = _make_sqlite_bytes(["create table session (id text)"])
        assert client.put(
            f"/api/t3-usage/files/opencode/opencode-{writer_b}.db", content=oc_db, headers=hdr_b
        ).status_code == 200
        cmp_res = client.post("/api/t3-usage/compact", headers=_basic_headers())
        assert cmp_res.status_code == 200 and cmp_res.json()["compacted_deltas"] == 1
        assert client.get("/api/t3-usage/status", headers=_basic_headers()).status_code == 200

        # Old conversation file can be pruned via management endpoint.
        conv_path = host_env.root_dir / "t3-usage/conversations/c1.db"
        old = time.time() - (100 * 86400)
        os.utime(conv_path, (old, old))
        pruned = client.post("/api/t3-usage/prune", json={"days": 30}, headers=_basic_headers())
        assert pruned.status_code == 200 and pruned.json()["removed"] >= 1


def test_bundle_accepts_host_grant_but_other_usage_routes_keep_writer_auth(host_env, monkeypatch):
    monkeypatch.setenv("APPS_BASE_DOMAIN", "apps.example.com")
    monkeypatch.delenv("FACTORY_INSTANCE_ROLE", raising=False)
    monkeypatch.delenv("FACTORY_HOST_GRANT_SECRET", raising=False)

    with TestClient(create_app()) as client:
        token_res = client.post(
            "/api/t3-usage/tokens",
            json={"sandbox_name": "box-grant", "endpoint": "https://factory.example"},
            headers=_basic_headers(),
        )
        assert token_res.status_code == 200
        writer_hdr = {"Authorization": f"Bearer {token_res.json()['T3_USAGE_TOKEN']}"}

        minted = client.post(
            "/api/host-grants",
            json={"method": "GET", "path": "/api/t3-usage/bundle"},
            headers=_basic_headers(),
        )
        assert minted.status_code == 200, minted.text
        grant = minted.json()["token"]

        # A verified grant via query or Bearer and a writer token all reach the bundle route.
        for response in (
            client.get("/api/t3-usage/bundle", params={"grant": grant}),
            client.get("/api/t3-usage/bundle", headers={"Authorization": f"Bearer {grant}"}),
            client.get("/api/t3-usage/bundle", headers=writer_hdr),
        ):
            assert response.status_code == 200
            assert response.headers["content-type"] == "application/gzip"
            with tarfile.open(fileobj=io.BytesIO(response.content), mode="r:gz") as archive:
                assert isinstance(archive.getnames(), list)

        # Missing, Basic-only, tampered, expired, and wrong-path credentials stay rejected.
        for headers in ({}, _basic_headers()):
            denied = client.get("/api/t3-usage/bundle", headers=headers)
            assert denied.status_code == 401
            assert denied.json() == {"detail": "T3 usage bearer token required"}

        tampered = client.get("/api/t3-usage/bundle", params={"grant": f"{grant}x"})
        assert tampered.status_code == 401
        assert tampered.json()["detail"] == "Invalid host grant."

        secret = grant_secret({"WEB_UI_PASSWORD": "secret-pw"})
        expired = mint_grant(
            secret, "GET", "/api/t3-usage/bundle", ttl_seconds=1, now=time.time() - 10,
        )[0]
        expired_res = client.get("/api/t3-usage/bundle", params={"grant": expired})
        assert expired_res.status_code == 401
        assert "Host grant expired" in expired_res.json()["detail"]

        wrong_path = client.post(
            "/api/host-grants",
            json={"method": "GET", "path": "/api/drive-backup/archives/a/download"},
            headers=_basic_headers(),
        )
        assert wrong_path.status_code == 200, wrong_path.text
        wrong_path_res = client.get(
            "/api/t3-usage/bundle", params={"grant": wrong_path.json()["token"]},
        )
        assert wrong_path_res.status_code == 401
        assert wrong_path_res.json()["detail"] == "Host grant does not cover this route."

        # A bundle grant never reaches manifest, files, or PUT, which keep writer-token auth.
        for target in (
            "/api/t3-usage/manifest",
            "/api/t3-usage/files/cache/usage-model-rates.json",
        ):
            assert client.get(
                target, headers={"Authorization": f"Bearer {grant}"},
            ).status_code == 401
            assert client.get(target, params={"grant": grant}).status_code == 401
        assert client.put(
            "/api/t3-usage/files/cache/deltas/test.json",
            content=b"{}",
            headers={"Authorization": f"Bearer {grant}"},
        ).status_code == 401

        # Only GET bundle is a direct route, so minting another method stays forbidden.
        assert client.post(
            "/api/host-grants",
            json={"method": "POST", "path": "/api/t3-usage/bundle"},
            headers=_basic_headers(),
        ).status_code == 403


def test_maintenance_allows_read_sync_and_defers_writes_with_503(host_env):
    with TestClient(create_app()) as client:
        tok = client.post(
            "/api/t3-usage/tokens",
            json={"sandbox_name": "maint", "endpoint": "https://factory.example"},
            headers=_basic_headers(),
        ).json()
        writer = tok["T3_USAGE_WRITER_ID"]
        hdr = {"Authorization": f"Bearer {tok['T3_USAGE_TOKEN']}"}

        close_res = client.post("/api/internal/maintenance/close", json={"owner": "deploy"}, headers=_basic_headers())
        assert close_res.status_code == 200

        # Reads stay 200 during maintenance.
        assert client.get("/api/t3-usage/manifest", headers=hdr).status_code == 200
        assert client.get("/api/t3-usage/bundle", headers=hdr).status_code == 200
        assert client.get("/api/t3-usage/status", headers=_basic_headers()).status_code == 200

        # Writes receive 503 Retry-After so sandboxes keep local records and retry later.
        put_res = client.put(
            f"/api/t3-usage/files/cache/deltas/{writer}.json",
            content=json.dumps({"version": 17, "files": {}, "models": [], "sessions": []}).encode(),
            headers=hdr,
        )
        assert put_res.status_code == 503
        assert put_res.headers.get("retry-after")

        client.post("/api/internal/maintenance/open", json={"owner": "deploy"}, headers=_basic_headers())


def test_host_state_and_t3_usage_backups_include_usage_store_plain_and_encrypted(tmp_path):
    from sandbox.host_config import HostConfig

    data_dir = tmp_path / "host"
    store = FactoryStateStore(data_dir)
    HostConfig(store).save("git_name", "sFactory0")
    usage = T3UsageStore(data_dir)
    delta_bytes = json.dumps({"version": 17, "files": {}, "models": [], "sessions": []}).encode()
    usage.put_writer_file("w1", "cache/deltas/w1.json", delta_bytes)
    usage.put_writer_file("w1", "conversations/c1.db", _make_sqlite_bytes(["create table steps (idx int, metadata blob)"]))
    usage.put_writer_file("w1", "opencode/opencode-w1.db", _make_sqlite_bytes(["create table session (id text)"]))

    # Encrypted state backup produces both factory.db.age and factory.db.t3-usage.tar.gz.age (mode 0600).
    pw_file = tmp_path / "pass.txt"
    pw_file.write_text("correct-horse-battery-staple-99\n", encoding="utf-8")
    bak_out = tmp_path / "backups" / "factory.db.age"
    bak_out.parent.mkdir()
    assert state_main(["backup", "--db-path", str(store.db_path), "--output", str(bak_out), "--passphrase-file", str(pw_file)]) == 0
    usage_bak = tmp_path / "backups" / "factory.db.t3-usage.tar.gz.age"
    assert bak_out.is_file() and usage_bak.is_file()
    assert (usage_bak.stat().st_mode & 0o777) == 0o600

    # Add post-backup mutation that restore must clean up cleanly.
    usage.put_writer_file("w2", "cache/deltas/w2.json", delta_bytes)
    assert state_main(["restore", "--db-path", str(store.db_path), "--input", str(bak_out), "--passphrase-file", str(pw_file), "--yes"]) == 0
    assert (usage.root / "cache/deltas/w1.json").is_file()
    assert not (usage.root / "cache/deltas/w2.json").exists()

    # Path traversal archive is rejected without destroying live store.
    bad_tar = tmp_path / "bad.tar.gz"
    with tarfile.open(bad_tar, "w:gz") as tar:
        info = tarfile.TarInfo("../evil.txt")
        payload = b"boom"
        info.size = len(payload)
        tar.addfile(info, io.BytesIO(payload))
    with pytest.raises(ValueError, match="Invalid path"):
        usage.restore_archive(bad_tar)
    assert (usage.root / "cache/deltas/w1.json").is_file()

    # Standalone t3-usage backup/restore subcommands work directly.
    plain_arc = tmp_path / "usage-only.tar.gz"
    assert t3_usage_cli_main(["backup", "--state-dir", str(data_dir), "--output", str(plain_arc)]) == 0
    assert t3_usage_cli_main(["restore", "--state-dir", str(data_dir), "--input", str(plain_arc), "--yes"]) == 0

    # Zero-byte placeholder DB files never break backup/restore archives.
    (usage.root / "conversations" / "zero-placeholder.db").write_bytes(b"")
    assert all(f["path"] != "conversations/zero-placeholder.db" for f in usage.manifest()["files"])
    assert t3_usage_cli_main(["backup", "--state-dir", str(data_dir), "--output", str(plain_arc)]) == 0
    assert t3_usage_cli_main(["restore", "--state-dir", str(data_dir), "--input", str(plain_arc), "--yes"]) == 0
