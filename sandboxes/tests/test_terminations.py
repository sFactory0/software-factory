"""Termination evidence: record persistence, classification, and reconciliation."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock

import modal

from sandbox.apps._hosting import probe_sandbox_observation
from sandbox.apps._features import SandboxFeatures
from sandbox.apps._store import FactoryStateStore
from sandbox.terminations import (
    SandboxTermination,
    TERMINATION_RETENTION,
    classify_observed_termination,
    delete_termination,
    get_termination,
    list_terminations,
    listing_entry,
    prune_terminations,
    reconcile_terminations,
    record_factory_termination,
    record_observed_termination,
    record_termination,
)


def _iso(dt: datetime) -> str:
    return dt.replace(microsecond=0).isoformat()


def _features(sandbox_id: str = "sb-1", **overrides) -> SandboxFeatures:
    base = dict(
        sandbox_id=sandbox_id,
        sandbox_name="demo-1234",
        app_name="demo",
        profile="alpha",
        backend="modal",
        t3=True,
        timeout_secs=86400,
        software_factory_commit="a" * 40,
        created_at="2026-12-15T00:00:00+00:00",
    )
    base.update(overrides)
    return SandboxFeatures(**base)


def _obs(state: str, **fields):
    return SimpleNamespace(state=state, **fields)


def test_termination_record_roundtrips_and_prunes_expired_rows(tmp_path):
    store = FactoryStateStore(root_dir=tmp_path)
    record = SandboxTermination(
        sandbox_id="sb-1",
        backend="modal",
        sandbox_name="demo-1234",
        app_name="demo",
        profile="alpha",
        reason="operator_terminated",
        source="factory",
        stopped_at="2026-12-15T01:00:00+00:00",
        observed_at="2026-12-15T01:00:00+00:00",
        exit_code=137,
    )

    saved = record_termination(store, record)

    loaded = get_termination(store, "sb-1")
    assert loaded is not None
    assert loaded.sandbox_id == "sb-1"
    assert loaded.reason == "operator_terminated"
    assert loaded.source == "factory"
    assert loaded.exit_code == 137
    assert saved.updated_at
    assert [item.sandbox_id for item in list_terminations(store)] == ["sb-1"]
    assert delete_termination(store, "sb-1") is True
    assert get_termination(store, "sb-1") is None
    assert delete_termination(store, "missing") is False

    # A new record prunes an old row; an explicit prune removes an aged row too.
    record_termination(store, record.model_copy(update={"updated_at": "2026-01-01T00:00:00+00:00"}))
    with store._tx() as conn:
        conn.execute(
            "UPDATE sandbox_terminations SET updated_at = ? WHERE sandbox_id = ?",
            ("2026-01-01T00:00:00+00:00", "sb-1"),
        )
    record_termination(store, record.model_copy(update={"sandbox_id": "sb-2"}))
    assert get_termination(store, "sb-1") is None
    assert get_termination(store, "sb-2") is not None
    with store._tx() as conn:
        conn.execute(
            "UPDATE sandbox_terminations SET updated_at = ? WHERE sandbox_id = ?",
            ("2026-01-01T00:00:00+00:00", "sb-2"),
        )
    assert prune_terminations(store, now=datetime.now(timezone.utc)) == 1
    assert get_termination(store, "sb-2") is None


def test_lifetime_classification_uses_exit_code_and_deadline():
    created = "2026-12-15T00:00:00+00:00"

    assert classify_observed_termination(
        created_at=created, timeout_secs=86400, exit_code=124,
        observed_at="2026-12-16T00:00:05+00:00",
    ) == "lifetime_reached"
    assert classify_observed_termination(
        created_at=created, timeout_secs=86400, exit_code=0,
        observed_at="2026-12-16T00:00:00+00:00",
    ) == "lifetime_reached"
    # Exit code 124/0 does not confirm a lifetime when observed well before the deadline.
    assert classify_observed_termination(
        created_at=created, timeout_secs=86400, exit_code=124,
        observed_at="2026-12-15T04:00:00+00:00",
    ) == "unknown"
    # A kill at or after the deadline still has no confirmed cause.
    assert classify_observed_termination(
        created_at=created, timeout_secs=86400, exit_code=137,
        observed_at="2026-12-16T01:00:00+00:00",
    ) == "unknown"
    assert classify_observed_termination(
        created_at=None, timeout_secs=86400, exit_code=124,
        observed_at="2026-12-16T00:00:05+00:00",
    ) == "unknown"
    assert classify_observed_termination(
        created_at=created, timeout_secs=None, exit_code=0,
        observed_at="2026-12-16T00:00:05+00:00",
    ) == "unknown"


def test_record_factory_termination_preserves_metadata_and_is_not_overwritten(tmp_path):
    store = FactoryStateStore(root_dir=tmp_path)
    store.record_sandbox_features(_features())

    confirmed = record_factory_termination(store, "sb-1", exit_code=137)

    assert confirmed.reason == "operator_terminated"
    assert confirmed.source == "factory"
    assert confirmed.stopped_at == confirmed.observed_at
    assert confirmed.sandbox_name == "demo-1234"
    assert confirmed.app_name == "demo"
    assert confirmed.profile == "alpha"
    assert confirmed.backend == "modal"
    assert confirmed.exit_code == 137

    observed = record_observed_termination(
        store, "sb-1", exit_code=137, observed_at="2026-12-15T02:00:00+00:00"
    )
    assert observed.source == "factory"
    assert observed.reason == "operator_terminated"
    assert get_termination(store, "sb-1").source == "factory"


def test_record_observed_termination_keeps_unknown_reason_and_evidence(tmp_path):
    store = FactoryStateStore(root_dir=tmp_path)
    features = _features(created_at="2026-12-15T00:00:00+00:00")

    early = record_observed_termination(
        store,
        "sb-early",
        features=features,
        exit_code=137,
        observed_at="2026-12-15T03:00:00+00:00",
    )

    assert early.reason == "unknown"
    assert early.source == "observed"
    assert early.stopped_at is None
    assert early.observed_at == "2026-12-15T03:00:00+00:00"
    assert early.exit_code == 137
    assert early.created_at == "2026-12-15T00:00:00+00:00"
    assert early.sandbox_name == "demo-1234"

    late = record_observed_termination(
        store,
        "sb-late",
        features=features,
        exit_code=124,
        observed_at="2026-12-16T00:01:00+00:00",
    )
    assert late.reason == "lifetime_reached"
    assert late.stopped_at is None


def test_reconcile_probes_disappeared_modal_records_and_skips_unknown_probes(tmp_path):
    store = FactoryStateStore(root_dir=tmp_path)
    store.record_sandbox_features(_features("sb-stopped-early", created_at="2026-12-15T00:00:00+00:00"))
    store.record_sandbox_features(_features("sb-unknown-probe"))
    store.record_sandbox_features(_features("sb-running", profile="beta"))
    store.record_sandbox_features(_features("sb-other-profile", profile="gamma"))

    probed: list[tuple[str, str | None]] = []

    def probe(sandbox_id: str, profile: str | None):
        probed.append((sandbox_id, profile))
        if sandbox_id == "sb-stopped-early":
            return _obs("terminated", exit_code=137, created_at="2026-12-15T00:00:00+00:00", timeout_secs=86400)
        if sandbox_id == "sb-unknown-probe":
            return _obs("unknown")
        return _obs("running")

    records = reconcile_terminations(
        store,
        [{"id": "sb-running", "running": True, "profile": "beta"}],
        profile="alpha",
        probe_fn=probe,
    )

    assert sorted(probed) == [("sb-stopped-early", "alpha"), ("sb-unknown-probe", "alpha")]
    by_id = {item.sandbox_id: item for item in records}
    assert set(by_id) == {"sb-stopped-early"}
    stopped = by_id["sb-stopped-early"]
    assert (stopped.reason, stopped.source, stopped.exit_code) == ("unknown", "observed", 137)
    assert get_termination(store, "sb-unknown-probe") is None
    assert get_termination(store, "sb-other-profile") is None
    assert listing_entry(stopped)["termination"]["reason"] == "unknown"


def test_reconcile_records_stopped_modal_listing_entries_and_docker_expiry(tmp_path):
    store = FactoryStateStore(root_dir=tmp_path)
    now = datetime.now(timezone.utc)
    created = now - timedelta(hours=24, minutes=1)
    store.record_sandbox_features(_features(
        "docker-expired",
        backend="docker",
        profile="alpha",
        expires_at=_iso(now - timedelta(minutes=1)),
    ))
    stopped_entry = {
        "id": "sb-modal-stopped",
        "name": "Stopped Box",
        "running": False,
        "exit_code": 124,
        "app_name": "demo",
        "profile": "alpha",
        "backend": "modal",
        "created_at": _iso(created),
        "timeout_secs": 86400,
    }

    reconcile_terminations(store, [stopped_entry], profile="alpha", probe_fn=lambda *_: _obs("unknown"))

    modal = get_termination(store, "sb-modal-stopped")
    assert modal is not None
    assert modal.reason == "lifetime_reached"
    assert modal.source == "observed"
    assert modal.exit_code == 124
    assert modal.stopped_at is None
    docker = get_termination(store, "docker-expired")
    assert docker is not None
    assert docker.reason == "lifetime_reached"
    assert docker.stopped_at is not None
    assert docker.backend == "docker"


def test_probe_sandbox_observation_returns_exit_code_and_tags():
    def probe(sb, *, error=None):
        def lookup(_sandbox_id, client=None):
            if error is not None:
                raise error
            return sb
        return probe_sandbox_observation(lambda _profile: None, lookup, "sb-1", None)

    class Handle:
        def __init__(self, code, tags=None, tag_error=None):
            self._code = code
            self._tags = tags or {}
            self._tag_error = tag_error

        def poll(self):
            return self._code

        def get_tags(self):
            if self._tag_error:
                raise self._tag_error
            return self._tags

    running = probe(Handle(None, {"created_at": "2026-12-15T00:00:00Z", "timeout_secs": "86400"}))
    assert (running.state, running.exit_code, running.created_at, running.timeout_secs) == (
        "running", None, "2026-12-15T00:00:00Z", 86400,
    )
    terminated = probe(Handle(137, tag_error=RuntimeError("tags unavailable")))
    assert (terminated.state, terminated.exit_code) == ("terminated", 137)
    missing = probe(MagicMock(), error=modal.exception.NotFoundError("gone"))
    assert (missing.state, missing.exit_code) == ("terminated", None)
    unknown = probe(MagicMock(), error=RuntimeError("network"))
    assert (unknown.state, unknown.exit_code) == ("unknown", None)


def test_termination_retention_is_three_days():
    assert TERMINATION_RETENTION == timedelta(days=3)


def test_listing_appends_recently_stopped_sandboxes_with_evidence(tmp_path):
    from sandbox.apps._sandbox_listing import enrich_sandbox_listing

    store = FactoryStateStore(root_dir=tmp_path)
    record_termination(
        store,
        SandboxTermination(
            sandbox_id="sb-stopped",
            backend="modal",
            sandbox_name="stopped-box",
            app_name="demo",
            profile="alpha",
            created_at="2026-12-15T00:00:00+00:00",
            timeout_secs=86400,
            reason="unknown",
            source="observed",
            observed_at="2026-12-15T04:00:00+00:00",
            exit_code=137,
        ),
    )
    record_termination(
        store,
        SandboxTermination(
            sandbox_id="sb-other-profile",
            backend="modal",
            profile="beta",
            reason="operator_terminated",
            source="factory",
            stopped_at="2026-12-15T04:00:00+00:00",
            observed_at="2026-12-15T04:00:00+00:00",
        ),
    )

    listed = enrich_sandbox_listing(
        store,
        [{"id": "sb-running", "name": "running", "running": True, "profile": "alpha"}],
        profile="alpha",
    )

    by_id = {row["id"]: row for row in listed}
    assert set(by_id) == {"sb-running", "sb-stopped"}
    stopped = by_id["sb-stopped"]
    assert stopped["running"] is False
    assert stopped["exit_code"] == 137
    assert stopped["termination"]["reason"] == "unknown"
    assert stopped["termination"]["observed_at"] == "2026-12-15T04:00:00+00:00"
    assert "termination" not in by_id["sb-running"]

    filtered = enrich_sandbox_listing(store, [], profile="alpha", app_name="other-app")
    assert filtered == []
