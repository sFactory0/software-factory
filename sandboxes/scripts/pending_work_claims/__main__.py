"""Run the helper as ``python3 sandboxes/scripts/pending_work_claims <command>``."""

from __future__ import annotations

import sys
from pathlib import Path

# Put sandboxes/ on the path so the package imports as scripts.pending_work_claims (as check_downloads.py does).
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.pending_work_claims.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
