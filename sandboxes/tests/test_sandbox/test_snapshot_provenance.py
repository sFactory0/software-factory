"""Snapshot repository and Factory creation provenance are read from source records, not the host."""

from unittest.mock import MagicMock, patch

from sandbox.provenance import normalize_factory_commit, resolve_launch_creation_provenance
from sandbox.snapshots import snapshot_repository_identity


def test_the_snapshot_identity_requires_a_recorded_owner():
    records = {
        "im-qualified": {
            "image_id": "im-qualified",
            "repository": "software-factory",
            "repository_owner": "Example-Org",
        },
        "im-bare": {"image_id": "im-bare", "repository": "software-factory"},
    }
    with patch(
        "sandbox.snapshots.get_snapshot",
        side_effect=lambda image_id, **_kw: records.get(image_id),
    ):
        assert snapshot_repository_identity("im-qualified") == "example-org/software-factory"
        assert snapshot_repository_identity("im-bare") is None
        assert snapshot_repository_identity("im-missing") is None


def test_commit_metadata_normalizes_only_hashes():
    assert normalize_factory_commit(" ABC1234 ") == "abc1234"
    assert normalize_factory_commit("unknown") is None
    assert normalize_factory_commit("z" * 7) is None
    assert normalize_factory_commit(None) is None


def test_snapshot_restore_preserves_the_snapshot_creation_commit_not_the_host_revision():
    source = {"image_id": "im-source", "software_factory_commit": "A" * 40, "software_factory_dirty": "1"}
    host = lambda _root: {
        "SOFTWARE_FACTORY_COMMIT": "b" * 40, "SOFTWARE_FACTORY_COMMIT_SHORT": "bbbbbbb",
        "SOFTWARE_FACTORY_REF": "main", "SOFTWARE_FACTORY_DIRTY": "0",
    }
    with patch("sandbox.snapshots.get_snapshot", return_value=source):
        provenance = resolve_launch_creation_provenance(host, None, from_snapshot="im-source")
    assert provenance["SOFTWARE_FACTORY_COMMIT"] == "a" * 40
    assert provenance["SOFTWARE_FACTORY_COMMIT_SHORT"] == "aaaaaaa"
    assert provenance["SOFTWARE_FACTORY_REF"] == "unknown"
    assert provenance["SOFTWARE_FACTORY_DIRTY"] == "1"


def test_legacy_snapshot_without_a_commit_restores_as_unknown_not_the_host_revision():
    host = lambda _root: {
        "SOFTWARE_FACTORY_COMMIT": "b" * 40, "SOFTWARE_FACTORY_COMMIT_SHORT": "bbbbbbb",
        "SOFTWARE_FACTORY_REF": "main", "SOFTWARE_FACTORY_DIRTY": "0",
    }
    with patch("sandbox.snapshots.get_snapshot", return_value={"image_id": "im-legacy"}):
        provenance = resolve_launch_creation_provenance(host, None, from_snapshot="im-legacy")
    assert provenance == {
        "SOFTWARE_FACTORY_COMMIT": "unknown",
        "SOFTWARE_FACTORY_COMMIT_SHORT": "unknown",
        "SOFTWARE_FACTORY_REF": "unknown",
        "SOFTWARE_FACTORY_DIRTY": "0",
    }


def test_snapshot_capture_records_the_source_sandbox_creation_commit():
    from sandbox.snapshots import capture_sandbox_snapshot

    sandbox = MagicMock()
    sandbox.get_tags.return_value = {
        "instance_name": "box-1", "repository": "software-factory",
        "software_factory_commit": "C" * 40, "software_factory_dirty": "1",
    }
    sandbox.exec.side_effect = lambda *args, **_kw: MagicMock(
        wait=MagicMock(return_value=0 if args and args[0] == "sync" else 1)
    )
    sandbox.snapshot_filesystem.return_value = MagicMock(object_id="im-captured")
    with (
        patch("modal.Sandbox.from_id", return_value=sandbox),
        patch("sandbox.snapshots._require_sandbox_launch_config", return_value=MagicMock()),
        patch("sandbox.snapshots.record_snapshot", return_value={"image_id": "im-captured"}) as record,
        patch(
            "sandbox.launcher.resolve_host_software_factory_provenance",
            side_effect=AssertionError("capture must not read host provenance"),
        ),
    ):
        capture_sandbox_snapshot("sb-source", client=MagicMock())
    assert record.call_args.kwargs["software_factory_commit"] == "c" * 40
    assert record.call_args.kwargs["software_factory_dirty"] == "1"


def test_recording_a_snapshot_never_defaults_to_the_host_revision(tmp_path):
    from sandbox import snapshots

    registry = tmp_path / "snapshots.json"
    with (
        patch("sandbox.snapshots.LOCAL_REGISTRY_FILE", registry),
        patch("sandbox.snapshots._get_modal_dict", return_value=None),
        patch(
            "sandbox.launcher.resolve_host_software_factory_provenance",
            side_effect=AssertionError("record_snapshot must not read host provenance"),
        ),
    ):
        record = snapshots.record_snapshot(image_id="im-legacy", sandbox_id="sb-1")
    assert record["software_factory_commit"] is None
