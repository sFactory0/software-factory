"""End-to-end cross-profile sync tests using real FastAPI routes and T3UsageSync."""

from __future__ import annotations

import base64
import json
from pathlib import Path
import sqlite3
import urllib.parse
import urllib.request

from fastapi.testclient import TestClient
import pytest

from sandbox.apps._store import FactoryStateStore, set_default_store
from sandbox.caddy_wildcard._rendering import render_wildcard_site
from sandbox.web import create_app
from shared.t3_usage_sync import T3UsageSync

pytestmark = pytest.mark.slow_sandbox


def _entry(tokens: int, provider: str = "claude", day: str = "2026-12-07") -> dict:
    return {
        "s": 1,
        "m": 1,
        "p": provider,
        "r": [[tokens, 0, 0, tokens, 0, 0, tokens, 0, day, 0.25, 0]],
        "t": [],
        "mr": 0,
        "o": 1,
        "gl": 0,
        "gh": 0,
        "cs": None,
    }


def _asgi_opener(client: TestClient):
    def _open(request: urllib.request.Request, timeout: float):
        parsed = urllib.parse.urlsplit(request.full_url)
        target = f"{parsed.path}?{parsed.query}" if parsed.query else parsed.path
        resp = client.request(
            request.get_method(),
            target,
            content=request.data,
            headers=dict(request.header_items()),
        )
        return resp.status_code, {k.lower(): v for k, v in resp.headers.items()}, resp.content

    return _open


def _basic_headers(user: str = "operator", password: str = "secret-pw") -> dict[str, str]:
    tok = base64.b64encode(f"{user}:{password}".encode()).decode("ascii")
    return {"Authorization": f"Basic {tok}"}


@pytest.fixture
def host_client(tmp_path, monkeypatch):
    monkeypatch.setenv("FACTORY_BACKEND_LOCAL", "1")
    monkeypatch.setenv("FACTORY_MAINTENANCE_TRACKING", "1")
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "secret-pw")
    monkeypatch.setenv("T3_USAGE_SECRET", "cross-profile-secret-key")
    store = FactoryStateStore(tmp_path / "host")
    set_default_store(store)
    with TestClient(create_app()) as client:
        yield client, store
    set_default_store(None)


def _mint(client: TestClient, name: str) -> dict[str, str]:
    res = client.post(
        "/api/t3-usage/tokens",
        json={"sandbox_name": name, "endpoint": "https://factory.example"},
        headers=_basic_headers(),
    )
    assert res.status_code == 200
    return res.json()


def _new_sandbox_syncer(tmp_path: Path, client: TestClient, creds: dict[str, str], label: str) -> T3UsageSync:
    root = tmp_path / label
    return T3UsageSync(
        storage_dir=root / "t3-storage",
        userdata_dir=root / "t3-userdata",
        home_dir=root / "home",
        usage_url=creds["T3_USAGE_URL"],
        usage_token=creds["T3_USAGE_TOKEN"],
        writer_id=creds["T3_USAGE_WRITER_ID"],
        http_opener=_asgi_opener(client),
    )


def _write_antigravity_live_db(syncer: T3UsageSync, filename: str, idx: int) -> None:
    live_dir = syncer.home_dir / ".gemini/antigravity-acp/conversations"
    live_dir.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(live_dir / filename) as db:
        db.execute("CREATE TABLE IF NOT EXISTS steps (idx INTEGER, metadata BLOB)")
        db.execute("CREATE TABLE IF NOT EXISTS conversation_blobs (text TEXT)")
        db.execute("INSERT INTO steps VALUES (?, ?)", (idx, b"\x01\x02"))
        db.execute("INSERT INTO conversation_blobs VALUES ('raw-chat-excluded')")
        db.commit()


def _write_opencode_db(syncer: T3UsageSync, session_id: str) -> None:
    oc = syncer.home_dir / ".local/share/opencode/opencode.db"
    oc.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(oc) as db:
        db.execute("CREATE TABLE IF NOT EXISTS session (id TEXT PRIMARY KEY)")
        db.execute("INSERT OR REPLACE INTO session VALUES (?)", (session_id,))
        db.commit()


def test_cross_profile_sandboxes_share_combined_history_and_recover_from_maintenance(tmp_path, host_client):
    client, _store = host_client
    opener = _asgi_opener(client)

    # Profile Alpha -> Sandbox A.
    creds_a = _mint(client, "alpha-sbx")
    sbx_a = _new_sandbox_syncer(tmp_path, client, creds_a, "profile-alpha")
    sbx_a.hydrate()
    sbx_a.userdata_dir.mkdir(parents=True, exist_ok=True)
    (sbx_a.userdata_dir / "usage-scan-cache-v17.json").write_text(json.dumps({
        "version": 17,
        "files": {"/root/.claude/projects/a.jsonl": _entry(100, "claude")},
        "sources": {"claude": {"tokens": 100}},
        "models": ["claude-sonnet"],
        "sessions": ["sess-a"],
    }))
    _write_antigravity_live_db(sbx_a, "conv-alpha.db", 1)
    _write_opencode_db(sbx_a, "oc-alpha")
    sbx_a.sync()

    # Simulate host maintenance outage while Sandbox A accumulates extra usage.
    client.post("/api/internal/maintenance/close", json={"owner": "upgrade"}, headers=_basic_headers())
    (sbx_a.userdata_dir / "usage-scan-cache-v17.json").write_text(json.dumps({
        "version": 17,
        "files": {
            "/root/.claude/projects/a.jsonl": _entry(100, "claude"),
            "/root/.codex/sessions/a2.jsonl": _entry(250, "codex"),
        },
        "sources": {"claude": {"tokens": 100}, "codex": {"tokens": 250}},
        "models": ["claude-sonnet"],
        "sessions": ["sess-a"],
    }))
    sbx_a.sync()
    assert sbx_a.status()["remote"]["pending_files"] >= 1
    assert (sbx_a.storage_cache / "deltas" / f"{creds_a['T3_USAGE_WRITER_ID']}.json").is_file()

    # Host exits maintenance -> next retry succeeds without double counting and subsequent idle tick is a no-op.
    client.post("/api/internal/maintenance/open", json={"owner": "upgrade"}, headers=_basic_headers())
    sbx_a.sync()
    assert sbx_a.status()["remote"]["pending_files"] == 0

    put_calls = []

    def counting_opener(request: urllib.request.Request, timeout: float):
        if request.get_method() == "PUT":
            put_calls.append(request.full_url)
        return opener(request, timeout)

    sbx_a._http_open = counting_opener
    sbx_a.sync()
    assert put_calls == []  # Idle 30s tick performs zero redundant PUTs.

    # Profile Beta -> Sandbox B hydrates Profile Alpha's combined history and appends its own work.
    creds_b = _mint(client, "beta-sbx")
    sbx_b = _new_sandbox_syncer(tmp_path, client, creds_b, "profile-beta")
    hydrated_b = sbx_b.hydrate()
    assert hydrated_b["caches"] == 1
    hydrated_b_doc = json.loads((sbx_b.userdata_dir / "usage-scan-cache-v17.json").read_text())
    assert set(hydrated_b_doc["files"]) == {"/root/.claude/projects/a.jsonl", "/root/.codex/sessions/a2.jsonl"}
    assert (sbx_b.storage_opencode / f"opencode-{creds_a['T3_USAGE_WRITER_ID']}.db").is_file()
    assert (sbx_b.storage_conversations / "conv-alpha.db").is_file()

    # Sandbox B adds its own Claude session and OpenCode session, then syncs.
    hydrated_b_doc["files"]["/root/.claude-profile/projects/b.jsonl"] = _entry(400, "claude")
    (sbx_b.userdata_dir / "usage-scan-cache-v17.json").write_text(json.dumps(hydrated_b_doc))
    _write_opencode_db(sbx_b, "oc-beta")
    sbx_b.sync()

    # Host compacts deltas -> Profile Gamma (Sandbox C) launches and receives unified history + cleans stale deltas.
    client.post("/api/t3-usage/compact", headers=_basic_headers())
    creds_c = _mint(client, "gamma-sbx")
    sbx_c = _new_sandbox_syncer(tmp_path, client, creds_c, "profile-gamma")
    sbx_c.hydrate()
    doc_c = json.loads((sbx_c.userdata_dir / "usage-scan-cache-v17.json").read_text())
    assert "/root/.claude/projects/a.jsonl" in doc_c["files"]
    assert "/root/.codex/sessions/a2.jsonl" in doc_c["files"]
    # Profile-mode paths canonicalize to /{root:claude}/... when localized under default roots.
    assert any(k.endswith("/projects/b.jsonl") for k in doc_c["files"])
    assert (sbx_c.storage_opencode / f"opencode-{creds_a['T3_USAGE_WRITER_ID']}.db").is_file()
    assert (sbx_c.storage_opencode / f"opencode-{creds_b['T3_USAGE_WRITER_ID']}.db").is_file()
    assert list((sbx_c.storage_cache / "deltas").glob("*.json")) == []


def test_snapshot_resume_receives_new_writer_id_and_preserves_combined_history(tmp_path, host_client):
    client, _store = host_client

    # Initial sandbox records data and gets snapshotted (disk copy).
    creds_orig = _mint(client, "snap-orig")
    orig = _new_sandbox_syncer(tmp_path, client, creds_orig, "snapshot-fs")
    orig.hydrate()
    orig.userdata_dir.mkdir(parents=True, exist_ok=True)
    (orig.userdata_dir / "usage-scan-cache-v17.json").write_text(json.dumps({
        "version": 17, "files": {"/root/.claude/projects/s1.jsonl": _entry(50)}, "sources": {}, "models": ["m"], "sessions": ["s1"],
    }))
    _write_opencode_db(orig, "oc-snap-1")
    orig.sync()

    # Concurrent sandbox writes another session to host while snapshot sits idle.
    creds_other = _mint(client, "concurrent")
    other = _new_sandbox_syncer(tmp_path, client, creds_other, "concurrent")
    other.hydrate()
    other_doc = json.loads((other.userdata_dir / "usage-scan-cache-v17.json").read_text())
    other_doc["files"]["/root/.claude/projects/s2.jsonl"] = _entry(75)
    (other.userdata_dir / "usage-scan-cache-v17.json").write_text(json.dumps(other_doc))
    other.sync()

    # Resumed sandbox boots on the same snapshot disk layout with a fresh T3_USAGE_WRITER_ID + token.
    creds_resumed = _mint(client, "snap-resumed")
    resumed = T3UsageSync(
        storage_dir=orig.storage_dir,
        userdata_dir=orig.userdata_dir,
        home_dir=orig.home_dir,
        usage_url=creds_resumed["T3_USAGE_URL"],
        usage_token=creds_resumed["T3_USAGE_TOKEN"],
        writer_id=creds_resumed["T3_USAGE_WRITER_ID"],
        http_opener=_asgi_opener(client),
    )
    resumed.hydrate()
    resumed_doc = json.loads((resumed.userdata_dir / "usage-scan-cache-v17.json").read_text())
    assert set(resumed_doc["files"]) == {"/root/.claude/projects/s1.jsonl", "/root/.claude/projects/s2.jsonl"}

    _write_opencode_db(resumed, "oc-snap-2")
    resumed.sync()
    # Original snapshot writer's files stay untouched; new writer uses its own filename.
    assert (resumed.storage_opencode / f"opencode-{creds_orig['T3_USAGE_WRITER_ID']}.db").is_file()
    assert (resumed.storage_opencode / f"opencode-{creds_resumed['T3_USAGE_WRITER_ID']}.db").is_file()


def test_caddy_wildcard_routes_t3_usage_directly_to_factory_backend():
    caddyfile = render_wildcard_site(
        "apps.example.com",
        dashboard_upstream="factory-backend:8000",
        dashboard_web_upstream="sandbox-dashboard-web:3000",
    )
    assert "@sandbox_dashboard_cli {" in caddyfile
    assert "/api/t3-usage/*" in caddyfile
    assert "/api/device-access/*" in caddyfile


def test_pull_bundle_chunks_large_manifests(tmp_path, host_client, monkeypatch):
    import shared.t3_usage_sync as sync_mod

    client, store = host_client
    creds = _mint(client, "chunk-check")
    usage_dir = store.root_dir / "t3-usage"
    for idx in range(5):
        p = usage_dir / "cache" / "deltas" / f"w{idx}.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"version": 17, "files": {f"/root/.codex/sessions/f{idx}.jsonl": _entry(10 + idx)}}))

    seen_urls: list[str] = []
    real_opener = _asgi_opener(client)

    def _recording_opener(request: urllib.request.Request, timeout: float):
        seen_urls.append(request.full_url)
        assert timeout >= 120.0
        return real_opener(request, timeout)

    monkeypatch.setattr(sync_mod, "BUNDLE_CHUNK_ITEMS", 2)
    syncer = T3UsageSync(
        storage_dir=tmp_path / "chunked-storage",
        userdata_dir=tmp_path / "chunked-userdata",
        home_dir=tmp_path / "chunked-home",
        usage_url=creds["T3_USAGE_URL"],
        usage_token=creds["T3_USAGE_TOKEN"],
        writer_id=creds["T3_USAGE_WRITER_ID"],
        http_opener=_recording_opener,
    )
    syncer.hydrate()

    bundle_calls = [u for u in seen_urls if "/bundle" in u]
    assert len(bundle_calls) == 3
    for idx in range(5):
        assert (syncer.storage_cache / "deltas" / f"w{idx}.json").is_file()
