"""The launch-time CPU and memory a Workstation Context reports (ADR 0189, ADR 0210).

Modal reports its request floor, its hard limit and the elastic burst. Docker Cloud and OpenShell report what they
configured and claim no burst. An unset value stays an explicit unknown, and no value is ever a hardcoded default.
"""

from __future__ import annotations

import json

import pytest

from sandbox.host_config import SandboxLimits, workstation_resources
from sandbox.workstation import ELASTIC_BURST, Resources, WorkstationContext, detect

pytestmark = pytest.mark.slow_sandbox


def _modal(cpu: int = 6, memory_mib: int = 12288) -> WorkstationContext:
    return WorkstationContext(
        kind="modal-sandbox", backend="modal", isolation="gvisor", sandbox_id="box-1",
        resources=workstation_resources(SandboxLimits(cpu=cpu, memory_mib=memory_mib), backend="modal"),
    )


def test_a_modal_context_reports_its_request_floor_and_hard_limit_with_elastic_burst():
    context = _modal()

    assert context.document()["resources"] == {
        "cpu": {"request": 0.125, "limit": 6},
        "memory": {"request_mib": 128, "limit_mib": 12288},
        "burst": ELASTIC_BURST,
    }
    text = context.markdown()
    assert "- CPU: request 0.125 CPU, limit 6 CPU" in text
    assert "- Memory: request 128 MiB, limit 12288 MiB" in text
    assert "burst elastically from the request up to the hard limit" in text
    assert "/proc/meminfo may show less than the burst limit" in text


def test_the_reported_memory_is_the_launch_limit_and_never_a_hardcoded_default():
    text = _modal(cpu=2, memory_mib=3072).markdown()

    assert "- Memory: request 128 MiB, limit 3072 MiB" in text
    assert "16384" not in text
    assert "16 GiB" not in text


def test_a_docker_cloud_size_reports_its_cpu_and_memory_and_claims_no_burst():
    resources = workstation_resources(SandboxLimits(cpu=4, memory_mib=8192, size="medium"), backend="docker")
    context = WorkstationContext(kind="docker-sandbox", backend="docker", isolation="container", resources=resources)

    assert context.document()["resources"] == {
        "size": "medium",
        "cpu": {"request": "unknown", "limit": 4},
        "memory": {"request_mib": "unknown", "limit_mib": 8192},
        "burst": "unknown",
    }
    text = context.markdown()
    assert "- Size: `medium`" in text
    assert "- CPU: request unknown, limit 4 CPU" in text
    assert "- Memory: request unknown, limit 8192 MiB" in text
    assert "- Burst: unknown" in text


def test_an_unset_openshell_limit_is_an_explicit_unknown_with_no_burst_claim():
    resources = workstation_resources(SandboxLimits(cpu=None, memory_mib=None), backend="openshell")
    context = WorkstationContext(kind="openshell-sandbox", backend="openshell", isolation="docker", resources=resources)

    assert context.document()["resources"] == {
        "cpu": {"request": "unknown", "limit": "unknown"},
        "memory": {"request_mib": "unknown", "limit_mib": "unknown"},
        "burst": "unknown",
    }
    environment = context.environment()
    assert environment["WORKSTATION_CPU_LIMIT"] == "unknown"
    assert environment["WORKSTATION_MEMORY_LIMIT_MIB"] == "unknown"
    assert environment["WORKSTATION_BURST"] == "unknown"
    assert "WORKSTATION_SIZE" not in environment


def test_a_set_openshell_limit_is_reported_as_configured_and_its_burst_stays_unknown():
    resources = workstation_resources(SandboxLimits(cpu=4, memory_mib=6144), backend="openshell")

    assert resources.document()["cpu"] == {"request": "unknown", "limit": 4}
    assert resources.document()["memory"] == {"request_mib": "unknown", "limit_mib": 6144}
    assert resources.document()["burst"] == "unknown"


def test_a_context_without_launch_resources_reports_every_value_unknown():
    context = WorkstationContext(kind="factory-host", backend="host", isolation="none")

    assert context.document()["resources"] == Resources().document()
    text = context.markdown()
    assert "- CPU: request unknown, limit unknown" in text
    assert "- Memory: request unknown, limit unknown" in text
    assert "- Burst: unknown" in text
    assert "- Size:" not in text


def test_the_environment_restores_the_same_launch_resources(tmp_path):
    context = _modal(cpu=6, memory_mib=12288)

    restored = detect(context.environment(), home=tmp_path)

    assert restored.resources == context.resources
    assert restored.document()["resources"] == context.document()["resources"]


def test_an_unreadable_environment_number_is_unknown_not_an_error():
    resources = Resources.from_environment({
        "WORKSTATION_CPU_LIMIT": "eight", "WORKSTATION_MEMORY_LIMIT_MIB": "", "WORKSTATION_CPU_REQUEST": "unknown",
    })

    assert resources == Resources()


def test_the_document_keeps_every_existing_field_beside_the_resources():
    context = WorkstationContext(
        kind="openshell-sandbox", backend="openshell", isolation="docker", parent_device="operator-laptop",
        device_id="device-1", sandbox_id="sandbox-1", hostname="laptop", repository="sFactory0/software-factory",
        manifest_version=1, manifest_digest="abc123", capabilities=("docker", "openshell"),
        access={"github": "none"}, unknown=("gpu",),
    )

    document = json.loads(json.dumps(context.document()))

    assert {
        "kind", "label", "backend", "isolation", "parent_device", "device_id", "sandbox_id", "hostname",
        "repository", "manifest", "capabilities", "access", "unknown", "resources",
    } <= set(document)
    assert document["parent_device"] == "operator-laptop"
    assert document["manifest"] == {"version": 1, "digest": "abc123"}
    assert document["resources"]["burst"] == "unknown"


def test_a_backend_without_a_declared_resource_contract_is_refused():
    with pytest.raises(ValueError, match="not declared for the 'gvisor' backend"):
        workstation_resources(SandboxLimits(cpu=1, memory_mib=1024), backend="gvisor")
