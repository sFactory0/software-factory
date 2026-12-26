"""Backend preflight: the pinned target keeps every check, and the previous live release is the rollback baseline.

Operator decision (run 10, option 1): the previous release may predate dashboard/docker-compose.stack.yml, so that one
file is waived for the rollback baseline only. The functional files and the maintenance route stay required.
"""

import re
from pathlib import Path

import pytest

from sandbox.deployments._runtime import DeploymentRuntime

COMPOSE_FILE = "dashboard/docker-compose.stack.yml"
FUNCTIONAL_FILES = ("sandboxes/sandbox/server.py", "sandboxes/sandbox/_host_routes.py", "sandboxes/Dockerfile")
MAINTENANCE_PATH = "/api/internal/maintenance/status"

# The preflight script imports this module from the checkout, so the fake app mirrors the two properties it checks.
WEB_MODULE = """
class MaintenanceMiddleware:
    pass


class _Layer:
    def __init__(self, cls):
        self.cls = cls


class _App:
    user_middleware = [_Layer(MaintenanceMiddleware)]

    def openapi(self):
        return {"paths": __PATHS__}


app = _App()
"""


def _release(root: Path, *, omit: tuple[str, ...] = (), maintenance_route: bool = True) -> Path:
    """A fake Factory Backend checkout with the required files, minus any listed in `omit`."""
    for rel in (*FUNCTIONAL_FILES, COMPOSE_FILE):
        if rel not in omit:
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text("# fixture\n", encoding="utf-8")
    package = root / "sandboxes" / "sandbox"
    package.mkdir(parents=True, exist_ok=True)
    (package / "__init__.py").write_text("", encoding="utf-8")
    paths = '{"%s": {}}' % MAINTENANCE_PATH if maintenance_route else "{}"
    (package / "web.py").write_text(WEB_MODULE.replace("__PATHS__", paths), encoding="utf-8")
    return root


def _runtime() -> DeploymentRuntime:
    # preflight_backend reads only its checkout argument, so no cloud or host configuration is needed.
    return object.__new__(DeploymentRuntime)


def test_complete_target_release_passes_preflight(tmp_path):
    _runtime().preflight_backend(_release(tmp_path))


def test_target_release_without_the_compose_file_is_refused(tmp_path):
    root = _release(tmp_path, omit=(COMPOSE_FILE,))

    with pytest.raises(RuntimeError, match=rf"missing Factory Backend files: {re.escape(COMPOSE_FILE)}$"):
        _runtime().preflight_backend(root)


def test_previous_release_without_the_compose_file_passes_as_rollback_baseline(tmp_path):
    root = _release(tmp_path, omit=(COMPOSE_FILE,))

    _runtime().preflight_backend(root, rollback_baseline=True)


@pytest.mark.parametrize("omitted", FUNCTIONAL_FILES)
def test_previous_release_still_requires_the_functional_files(tmp_path, omitted):
    root = _release(tmp_path, omit=(omitted,))

    with pytest.raises(RuntimeError, match=re.escape(omitted)):
        _runtime().preflight_backend(root, rollback_baseline=True)


def test_previous_release_still_requires_the_maintenance_route(tmp_path):
    root = _release(tmp_path, omit=(COMPOSE_FILE,), maintenance_route=False)

    with pytest.raises(RuntimeError, match="Maintenance route is required"):
        _runtime().preflight_backend(root, rollback_baseline=True)


@pytest.mark.parametrize(
    ("rollback_baseline", "expected"),
    (
        (False, "Pinned commit missing Factory Backend files: sandboxes/sandbox/server.py"),
        (True, "Previous release checkout: Pinned commit missing Factory Backend files: sandboxes/sandbox/server.py"),
    ),
)
def test_refusal_names_the_checkout_that_failed(tmp_path, rollback_baseline, expected):
    root = _release(tmp_path, omit=("sandboxes/sandbox/server.py",))

    with pytest.raises(RuntimeError) as refused:
        _runtime().preflight_backend(root, rollback_baseline=rollback_baseline)

    assert str(refused.value) == expected
