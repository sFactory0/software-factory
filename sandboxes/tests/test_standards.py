"""Repository standards and line budget ratchet tests.

Enforces ADR 0026 and ADR 0027 and AGENTS.md Universal File Line Budget (<= 500 lines),
and the AGENTS.md size cap (<= 70 lines) that keeps agent instructions to rules and pointers.
It also keeps pytest module names unique across sandboxes/tests (testing.md, "Keep tests isolated").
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


TESTS_ROOT = Path(__file__).resolve().parent


def prepend_module_name(path: Path) -> str:
    """Return the module name pytest's default prepend import mode gives a test file.

    Mirrors _pytest.pathlib.resolve_package_path and compute_module_name: walk up while the
    directories hold __init__.py, name the module from the top-most such package, and fall back
    to the file stem when the file's own directory is not a package.
    """
    top = None
    for parent in path.parents:
        if not (parent / "__init__.py").is_file() or not parent.name.isidentifier():
            break
        top = parent
    if top is None:
        return path.stem
    names = list(path.with_suffix("").relative_to(top.parent).parts)
    if names[-1] == "__init__":
        names.pop()
    return ".".join(names)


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

    def test_test_module_names_are_unique_under_pytest_prepend_naming(self):
        """Every module under sandboxes/tests, except conftest.py, has its own pytest module name.

        Two files with one name fail collection together, so compare dotted names, not basenames:
        a stem such as test_store.py may repeat in packages whose dotted names stay distinct.
        """
        owners: dict[str, list[str]] = {}
        for path in sorted(TESTS_ROOT.rglob("*.py")):
            if path.name != "conftest.py":
                name = prepend_module_name(path)
                owners.setdefault(name, []).append(str(path.relative_to(TESTS_ROOT)))
        self.assertGreater(len(owners), 10, "Sanity check: expected multiple test modules")
        duplicates = {name: paths for name, paths in owners.items() if len(paths) > 1}
        lines = [f"  {name}: {', '.join(paths)}" for name, paths in sorted(duplicates.items())]
        self.assertFalse(
            duplicates,
            "Test module names collide under pytest's prepend naming; rename one module of each pair:\n"
            + "\n".join(lines),
        )
