"""Working-copy fixtures: a real SQLite store in a temporary directory, a controlled clock, and an in-memory Modal."""

from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from sign_in_volumes_support import build


@pytest.fixture
def h(tmp_path):
    return build(tmp_path)


@pytest.fixture
def launching(h):
    """Run a launch's claim-and-mount block for one sandbox, yielding the mounted environment and the launch log."""

    @contextmanager
    def launch(sandbox: str = "sb-1", *, sign_ins=None, config=None, enabled=True, providers_env=None):
        from sandbox.sign_in_volumes import working_copies_for_launch

        env, volumes, tags, logs = dict(providers_env or {}), {}, {"instance_name": sandbox, "app_name": "repo"}, []
        request = SimpleNamespace(profile=None, sign_ins=sign_ins)
        with working_copies_for_launch(h.config() if config is None else config, request, None, env, volumes, tags,
                                       logs.append, enabled=enabled, service=h.service, in_process=True) as copies:
            yield SimpleNamespace(env=env, volumes=volumes, tags=tags, logs=logs, copies=copies)

    return launch
