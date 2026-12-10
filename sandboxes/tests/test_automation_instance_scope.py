"""Automation runtime containers are scoped to the factory instance that owns them (ADR 0184)."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
from unittest.mock import patch

from sandbox.automation_runtime._docker import RunContainer


RUN_ID = "a" * 32


class FakeRunner:
    def __init__(self, *, inspect_payload: str | None = None, running: str = ""):
        self.calls: list[list[str]] = []
        self.inspect_payload = inspect_payload
        self.running = running

    def __call__(self, argv, **_kwargs):
        self.calls.append(list(argv))
        if argv[1] == "inspect":
            if self.inspect_payload is None:
                return subprocess.CompletedProcess(argv, 1, "", "")
            return subprocess.CompletedProcess(argv, 0, self.inspect_payload, "")
        if argv[1] == "ps":
            return subprocess.CompletedProcess(argv, 0, self.running, "")
        return subprocess.CompletedProcess(argv, 0, "container-id\n", "")


def test_live_factory_keeps_the_existing_container_and_label_names(tmp_path: Path):
    with patch.dict(os.environ, {}, clear=True):
        runtime = RunContainer(tmp_path, RUN_ID, host_root=tmp_path, runner=FakeRunner())
    assert runtime.instance == "live"
    assert runtime.name == f"factory-automation-{RUN_ID}"
    assert runtime.label_key == "software-factory.automation-run"


def test_staging_factory_scopes_container_names_and_labels(tmp_path: Path):
    env = {"FACTORY_INSTANCE_ROLE": "staging"}
    with patch.dict(os.environ, env, clear=True):
        runtime = RunContainer(tmp_path, RUN_ID, host_root=tmp_path, runner=FakeRunner())
    assert runtime.instance == "staging"
    assert runtime.name == f"factory-staging-automation-{RUN_ID}"
    assert runtime.label_key == "software-factory.automation-run.staging"


def test_start_filters_by_instance_label_and_tags_its_container(tmp_path: Path):
    runner = FakeRunner()
    env = {"FACTORY_INSTANCE_ROLE": "staging"}
    with patch.dict(os.environ, env, clear=True):
        runtime = RunContainer(tmp_path, RUN_ID, host_root=tmp_path, runner=runner)
    runtime.make_accessible = lambda: None
    runtime.start("example/image:latest")

    ps = next(call for call in runner.calls if call[1] == "ps")
    assert "label=software-factory.automation-run.staging" in ps
    run = next(call for call in runner.calls if call[1] == "run")
    assert f"{runtime.label_key}={RUN_ID}" in run
    assert "software-factory.instance=staging" in run


def test_inspect_rejects_a_container_without_this_instance_label(tmp_path: Path):
    payload = json.dumps({"Config": {"Labels": {"software-factory.automation-run": RUN_ID}}})
    runner = FakeRunner(inspect_payload=payload)
    env = {"FACTORY_INSTANCE_ROLE": "staging"}
    with patch.dict(os.environ, env, clear=True):
        runtime = RunContainer(tmp_path, RUN_ID, host_root=tmp_path, runner=runner)
    try:
        runtime.inspect()
    except Exception as exc:  # noqa: BLE001 - the specific error text is asserted below
        assert "already used by a different workload" in str(exc)
    else:
        raise AssertionError("staging inspect accepted a live-labelled container")
