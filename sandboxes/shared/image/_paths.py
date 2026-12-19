"""Filesystem anchors and dot-directory resolution for the sandbox image.

Paths are derived from this file's location, so every staged file resolves to
the place it did when the image was one module (`shared/image.py`)."""

from pathlib import Path

SHARED_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = Path(__file__).resolve().parents[2]


def _is_dir(path: Path) -> bool:
    try:
        return path.is_dir()
    except OSError:
        return False


def _is_file(path: Path) -> bool:
    try:
        return path.is_file()
    except OSError:
        return False


def _resolve_dir(*candidates: Path) -> Path:
    for candidate in candidates:
        if _is_dir(candidate):
            return candidate
    return candidates[0]


def _resolve_file(filename: str, *candidate_dirs: Path) -> Path:
    for candidate_dir in candidate_dirs:
        candidate_file = candidate_dir / filename
        if _is_file(candidate_file):
            return candidate_file
    return candidate_dirs[0] / filename


LOCAL_SCRIPTS_DIR = _resolve_dir(
    REPO_ROOT / "scripts",
    REPO_ROOT / ".scripts",
    Path("/root/.scripts"),
    Path("/root/scripts"),
)

_SCRIPTS_SEARCH_DIRS = (
    LOCAL_SCRIPTS_DIR,
    REPO_ROOT / "scripts",
    REPO_ROOT / ".scripts",
    Path("/root/.scripts"),
    Path("/root/scripts"),
)

REMOTE_SANDBOX_RUNTIME_DIR = "/opt/sandboxes/sandbox"
