"""Backend preflight: the pinned target keeps every check, and the previous live release is the rollback baseline.

Operator decision (run 10, option 1): the previous release may predate dashboard/docker-compose.stack.yml, so that one
file is waived for the rollback baseline only. The functional files and the maintenance route stay required.
"""

import re
from pathlib import Path

import pytest

from sandbox.deployment_host._store import DeploymentStore
from sandbox.deployments._pipeline import execute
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
        (True, "Previous release checkout is missing Factory Backend files: sandboxes/sandbox/server.py"),
    ),
)
def test_refusal_names_the_checkout_that_failed(tmp_path, rollback_baseline, expected):
    root = _release(tmp_path, omit=("sandboxes/sandbox/server.py",))

    with pytest.raises(RuntimeError) as refused:
        _runtime().preflight_backend(root, rollback_baseline=rollback_baseline)

    assert str(refused.value) == expected


@pytest.mark.parametrize("omitted", FUNCTIONAL_FILES)
def test_previous_release_refusal_names_the_previous_release_not_the_pinned_commit(tmp_path, omitted):
    root = _release(tmp_path, omit=(omitted,))

    with pytest.raises(RuntimeError) as refused:
        _runtime().preflight_backend(root, rollback_baseline=True)

    assert str(refused.value) == f"Previous release checkout is missing Factory Backend files: {omitted}"


@pytest.mark.parametrize("omitted", (*FUNCTIONAL_FILES, COMPOSE_FILE))
def test_target_refusal_keeps_the_pinned_commit_wording(tmp_path, omitted):
    root = _release(tmp_path, omit=(omitted,))

    with pytest.raises(RuntimeError) as refused:
        _runtime().preflight_backend(root)

    assert str(refused.value) == f"Pinned commit missing Factory Backend files: {omitted}"


# execute() checks sandboxes/sandbox/server.py in the target and in the previous release before any host change.
EARLIER = "1" * 40  # the running Factory Backend commit, recorded by an earlier ready Core Factory Stack job
TARGET = "a" * 40  # the pinned commit of the rollout under test


class _PipelineRuntime:
    """Just enough Factory Host surface for execute() to reach that loop; one checkout lacks the server module."""

    def __init__(self, *, without_server_in):
        self.values = {}
        self.origin = "https://factory.test"
        self.domain = "factory.test"
        self.without_server_in = without_server_in

    def checkout(self, path, commit):
        path.mkdir(parents=True, exist_ok=True)
        if path.name != self.without_server_in:
            (path / "sandboxes" / "sandbox").mkdir(parents=True)
            (path / "sandboxes" / "sandbox" / "server.py").write_text("", encoding="utf-8")
        return path

    def previous_configuration(self):
        return {}

    def version(self):
        return {"commit": EARLIER}

    def snapshot(self, values):
        return "snapshot-id"

    def preflight_backend(self, root, rollback_baseline=False):
        pass


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("FACTORY_DEPLOYMENT_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("FACTORY_DEPLOYMENT_SNAPSHOT_DIR", str(tmp_path / "snapshots"))
    host_store = DeploymentStore(root_dir=tmp_path / "state")
    host_store.set_submissions(True)
    host_store.set_enabled(True)
    host_store.activate_config("factory-config-" + "c" * 40)
    return host_store


@pytest.mark.parametrize(
    ("without_server_in", "expected"),
    (
        ("release", "Pinned backend deployment definition is missing."),
        ("previous", "Previous release checkout is missing the backend deployment definition."),
    ),
)
def test_pipeline_refusal_names_the_checkout_missing_the_backend_definition(store, without_server_in, expected):
    earlier = store.jobs("dashboard").create()
    store.jobs("dashboard").update(
        earlier.deploy_id, status="ready", commit=EARLIER, commit_short=EARLIER[:7],
        component_outcomes=[{"component": "factory-backend", "action": "updated", "status": "passed"}],
    )
    job = store.jobs("dashboard").create()
    job = store.jobs("dashboard").update(job.deploy_id, commit=TARGET, commit_short=TARGET[:7])
    runtime = _PipelineRuntime(without_server_in=without_server_in)

    result = execute(job.deploy_id, store, runtime_factory=lambda log: runtime, sleep=lambda _seconds: None)

    assert result.status == "failed"
    assert result.error == expected
