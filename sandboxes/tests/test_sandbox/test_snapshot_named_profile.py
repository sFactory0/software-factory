"""Snapshot capture for a named Modal Profile raises for an unknown name (ADR 0045 amendment 2026-12-27).

The environment client never serves a named profile, so an unknown name captures nothing and records nothing.
"""

import unittest
from unittest.mock import patch

from sandbox.profiles import ProfileConfigError
from sandbox.snapshots import capture_sandbox_snapshot


@patch("sandbox.snapshots.record_snapshot")
class TestSnapshotNamedProfile(unittest.TestCase):
    @patch("sandbox.profiles.load_profiles_config", return_value={})
    @patch("modal.Sandbox.from_id")
    @patch("sandbox.snapshots._require_sandbox_launch_config")
    def test_capture_for_an_unknown_named_profile_raises_and_captures_nothing(
        self, _mock_config, mock_from_id, _mock_profiles, mock_record
    ):
        with self.assertRaisesRegex(ProfileConfigError, "profile 'test-prof' is not configured"):
            capture_sandbox_snapshot("sb-999", profile="test-prof")
        mock_from_id.assert_not_called()
        mock_record.assert_not_called()


if __name__ == "__main__":
    unittest.main()
