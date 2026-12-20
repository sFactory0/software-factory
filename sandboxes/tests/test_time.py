"""Shared UTC timestamp helpers preserve both recorded ISO timestamp shapes."""

from datetime import UTC, datetime
from unittest.mock import patch

from sandbox import _time


def test_shared_time_helpers_keep_each_iso_shape():
    fixed = datetime(2026, 12, 20, 10, 11, 12, 345678, tzinfo=UTC)
    with patch.object(_time, "datetime") as clock:
        clock.now.return_value = fixed
        assert _time.now_iso() == "2026-12-20T10:11:12Z"
        assert _time.utc_now_iso() == "2026-12-20T10:11:12.345678+00:00"
