"""check-sf reports the launch-time CPU and memory of the workstation (ADR 0189, ADR 0190).

The report reads the installed Workstation Context first and the WORKSTATION_* environment second. A context written
before the resource fields existed still reports every value as unknown, and no value is a hardcoded default.
"""

from __future__ import annotations

import json
from pathlib import Path

from shared import sandbox_context
from shared.sandbox_context_format import format_context

MODAL_BURST = (
    "CPU and memory burst elastically from the request up to the hard limit. "
    "/proc/meminfo may show less than the burst limit, so do not read it as the sandbox cap."
)
MODAL_RESOURCES = {
    "cpu": {"request": 0.125, "limit": 6},
    "memory": {"request_mib": 128, "limit_mib": 12288},
    "burst": MODAL_BURST,
}


def _report(tmp_path: Path, env: dict[str, str]) -> dict:
    """A report that reads only the given environment: no real /etc/factory file and no real home directory."""
    base = {"HOME": str(tmp_path), "WORKSTATION_CONTEXT_FILE": str(tmp_path / "absent.json"), **env}
    return sandbox_context.gather(cwd=tmp_path, env=base, version_file=tmp_path / "absent-version.json")


def _document(tmp_path: Path, document: dict) -> dict[str, str]:
    path = tmp_path / "workstation.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    return {"WORKSTATION_CONTEXT_FILE": str(path)}


def test_the_installed_context_reports_the_launch_limit_and_its_burst(tmp_path):
    document = {"kind": "modal-sandbox", "label": "Modal gVisor Sandbox", "resources": MODAL_RESOURCES}
    report = _report(tmp_path, _document(tmp_path, document))

    assert report["workstation"]["resources"] == MODAL_RESOURCES
    text = format_context(report)
    assert "CPU:" in text and "request 0.125 CPU, limit 6 CPU" in text
    assert "Memory:" in text and "request 128 MiB, limit 12288 MiB" in text
    assert "burst elastically from the request up to the hard limit" in text
    assert "16384" not in text


def test_a_context_written_before_the_resource_fields_reports_them_unknown(tmp_path):
    report = _report(tmp_path, _document(tmp_path, {"kind": "modal-sandbox", "label": "Modal gVisor Sandbox"}))

    text = format_context(report)
    assert "request unknown, limit unknown" in text
    assert "Burst:" in text
    assert "Size:" not in text


def test_the_environment_fallback_reports_the_same_resources_without_an_installed_document(tmp_path):
    env = {
        "WORKSTATION_KIND": "modal-sandbox",
        "WORKSTATION_CPU_REQUEST": "0.125",
        "WORKSTATION_CPU_LIMIT": "6",
        "WORKSTATION_MEMORY_REQUEST_MIB": "128",
        "WORKSTATION_MEMORY_LIMIT_MIB": "12288",
        "WORKSTATION_BURST": MODAL_BURST,
    }

    report = _report(tmp_path, env)

    assert report["workstation"]["source"] == "environment"
    assert report["workstation"]["resources"] == MODAL_RESOURCES


def test_an_unreadable_or_absent_environment_resource_is_unknown(tmp_path):
    env = {"WORKSTATION_KIND": "openshell-sandbox", "WORKSTATION_CPU_LIMIT": "eight", "WORKSTATION_CPU_REQUEST": "unknown"}

    resources = _report(tmp_path, env)["workstation"]["resources"]

    assert resources == {
        "cpu": {"request": "unknown", "limit": "unknown"},
        "memory": {"request_mib": "unknown", "limit_mib": "unknown"},
        "burst": "unknown",
    }


def test_a_docker_cloud_size_is_reported_with_its_cpu_and_memory(tmp_path):
    env = {
        "WORKSTATION_KIND": "docker-sandbox",
        "WORKSTATION_SIZE": "medium",
        "WORKSTATION_CPU_LIMIT": "4",
        "WORKSTATION_MEMORY_LIMIT_MIB": "8192",
        "WORKSTATION_CPU_REQUEST": "unknown",
        "WORKSTATION_MEMORY_REQUEST_MIB": "unknown",
        "WORKSTATION_BURST": "unknown",
    }

    report = _report(tmp_path, env)
    text = format_context(report)

    assert report["workstation"]["resources"]["size"] == "medium"
    assert "Size:" in text and "medium" in text
    assert "request unknown, limit 4 CPU" in text
    assert "request unknown, limit 8192 MiB" in text
    assert "Burst:" in text and "unknown" in text
