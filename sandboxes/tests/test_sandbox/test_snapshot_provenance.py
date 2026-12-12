"""A snapshot's Factory scope needs its recorded owner, never only the bare repository name."""

from unittest.mock import patch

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
