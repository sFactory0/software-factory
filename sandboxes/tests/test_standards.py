"""Repository standards and line budget ratchet tests.

Enforces ADR 0026 and ADR 0027 and AGENTS.md Universal File Line Budget (<= 500 lines),
and the AGENTS.md size cap (<= 70 lines) that keeps agent instructions to rules and pointers.
"""

import os
from pathlib import Path
import unittest

MAX_PHYSICAL_LINES = 500
EXCLUDED_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", ".modal", "resource-plane"}
MAX_AGENTS_LINES = 70
AGENTS_EXCLUDED_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", ".modal", ".next"}


def get_repo_python_files(repo_root: Path) -> list[Path]:
    """Finds all Python files in the repository subject to the line budget."""
    py_files = []
    for p in repo_root.rglob("*.py"):
        if any(part in EXCLUDED_DIRS for part in p.parts):
            continue
        py_files.append(p)
    return py_files


class TestCodeStandards(unittest.TestCase):
    def setUp(self):
        root = Path(__file__).resolve().parents[2]
        self.repo_root = root if (root / "GLOSSARY.md").exists() else Path(__file__).resolve().parents[1]

    def test_universal_file_line_budget(self):
        """All production and test Python files must not exceed 500 physical lines."""
        violations = []
        py_files = get_repo_python_files(self.repo_root)

        self.assertGreater(len(py_files), 10, "Sanity check: expected multiple python files in repo")

        for py_file in py_files:
            rel_path = py_file.relative_to(self.repo_root)
            line_count = len(py_file.read_text(encoding="utf-8").splitlines())
            if line_count > MAX_PHYSICAL_LINES:
                violations.append((str(rel_path), line_count))

        if violations:
            msg = (
                f"Universal File Line Budget violation (ADR 0026 / ADR 0027 / AGENTS.md):\n"
                f"The following {len(violations)} file(s) exceed the {MAX_PHYSICAL_LINES}-line limit:\n"
            )
            for file_path, lines in violations:
                msg += f"  • {file_path}: {lines} lines (+{lines - MAX_PHYSICAL_LINES})\n"
            msg += "\nDecompose oversized files into deep directory modules or subsystem suites."
            self.fail(msg)

    def test_agents_files_stay_within_the_progressive_disclosure_cap(self):
        """Every AGENTS.md holds rules and pointers only: at most 70 physical lines."""
        overlong = []
        for dirpath, dirnames, filenames in os.walk(self.repo_root):
            dirnames[:] = [name for name in dirnames if name not in AGENTS_EXCLUDED_DIRS]
            if "AGENTS.md" not in filenames:
                continue
            path = Path(dirpath, "AGENTS.md")
            line_count = len(path.read_text(encoding="utf-8").splitlines())
            if line_count > MAX_AGENTS_LINES:
                overlong.append((str(path.relative_to(self.repo_root)), line_count))
        self.assertFalse(
            overlong,
            f"AGENTS.md must stay at or under {MAX_AGENTS_LINES} lines: {overlong}. "
            "Move detail into system-map/ or a doc and keep a pointer.",
        )
