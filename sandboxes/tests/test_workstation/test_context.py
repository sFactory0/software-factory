from __future__ import annotations

import json
from pathlib import Path

from sandbox.workstation import ELASTIC_BURST, Resources, WorkstationContext, detect


def test_explicit_openshell_identity_is_read_from_the_launcher_environment():
    context = detect({
        "WORKSTATION_KIND": "openshell-sandbox",
        "WORKSTATION_BACKEND": "openshell",
        "WORKSTATION_ISOLATION": "docker",
        "WORKSTATION_PARENT_DEVICE": "operator-laptop",
        "WORKSTATION_SANDBOX_ID": "sandbox-1",
        "WORKSTATION_MANIFEST_VERSION": "1",
        "WORKSTATION_MANIFEST_DIGEST": "abc123",
        "WORKSTATION_CAPABILITIES": "t3,docker,openshell",
        "WORKSTATION_REPOSITORY": "sFactory0/software-factory",
    }, home=Path("/tmp/nonexistent-home"))
    assert context.kind == "openshell-sandbox"
    assert context.backend == "openshell"
    assert context.parent_device == "operator-laptop"
    assert context.capabilities == ("docker", "openshell", "t3")
    assert context.document()["manifest"] == {"version": 1, "digest": "abc123"}


def test_modal_container_detects_gvisor_and_vm_from_the_runtime_environment():
    gvisor = detect({"SANDBOX_NAME": "box-1", "ENABLE_T3": "1"}, home=Path("/tmp/nonexistent-home"))
    vm = detect({"SANDBOX_NAME": "box-1", "ENABLE_DOCKER": "1", "ENABLE_T3": "1"}, home=Path("/tmp/nonexistent-home"))
    assert (gvisor.kind, gvisor.isolation) == ("modal-sandbox", "gvisor")
    assert (vm.kind, vm.isolation) == ("modal-vm-sandbox", "vm")
    assert "t3" in gvisor.capabilities


def test_trusted_device_identity_comes_from_the_installed_device_file(tmp_path):
    config = tmp_path / ".config" / "software-factory"
    config.mkdir(parents=True)
    (config / "device.env").write_text("DEVICE_ID=device-1\nBACKEND=https://factory.example\n", encoding="utf-8")
    context = detect({}, home=tmp_path)
    assert context.kind == "trusted-device"
    assert context.device_id == "device-1"
    assert context.environment()["WORKSTATION_KIND"] == "trusted-device"


def test_factory_host_is_detected_from_its_local_backend_marker():
    context = detect({"FACTORY_BACKEND_LOCAL": "1"}, home=Path("/tmp/nonexistent-home"))
    assert context.kind == "factory-host"
    assert context.access == {"factory_host": "admin"}


def test_markdown_names_the_stable_facts_and_explicit_unknowns():
    context = WorkstationContext(
        kind="openshell-sandbox",
        backend="openshell",
        isolation="docker",
        parent_device="operator-laptop",
        sandbox_id="sandbox-1",
        repository="sFactory0/software-factory",
        manifest_version=1,
        manifest_digest="abc123",
        capabilities=("docker", "openshell"),
        unknown=("gpu",),
    )
    text = context.markdown()
    assert "**OpenShell Development Sandbox**" in text
    assert "Parent device: `operator-laptop`" in text
    assert "Image Manifest: revision 1 (`abc123`)" in text
    assert "Unknown here: gpu" in text


def test_agent_access_lines_appear_only_when_factory_host_is_available():
    available = WorkstationContext(
        kind="modal-sandbox", backend="modal", isolation="gvisor",
        access={"factory_host": "available"},
    ).markdown()
    unavailable = WorkstationContext(
        kind="modal-sandbox", backend="modal", isolation="gvisor",
        access={"factory_host": "none"},
    ).markdown()
    assert "modal-sandbox agent-session start" in available
    assert "modal-sandbox agent-session end <workflow_id>" in available
    assert "agent-session" not in unavailable


def test_document_is_json_serializable_and_environment_drops_empty_values():
    context = WorkstationContext(kind="unknown", unknown=("workstation kind",))
    assert json.loads(json.dumps(context.document()))["kind"] == "unknown"
    assert context.environment() == {
        "WORKSTATION_KIND": "unknown",
        "WORKSTATION_LABEL": "Unknown workstation",
        "WORKSTATION_CPU_REQUEST": "unknown",
        "WORKSTATION_CPU_LIMIT": "unknown",
        "WORKSTATION_MEMORY_REQUEST_MIB": "unknown",
        "WORKSTATION_MEMORY_LIMIT_MIB": "unknown",
        "WORKSTATION_BURST": "unknown",
        "WORKSTATION_UNKNOWN": "workstation kind",
    }


def test_installed_context_file_is_the_fallback_when_the_environment_has_no_identity(tmp_path):
    context = WorkstationContext(
        kind="modal-vm-sandbox",
        backend="modal",
        isolation="vm",
        sandbox_id="sb-1",
        repository="software-factory",
        manifest_version=1,
        manifest_digest="abc123",
        capabilities=("browser", "docker", "t3"),
        access={"factory_host": "available", "github": "available"},
        resources=Resources(
            cpu_request=0.125,
            cpu_limit=8,
            memory_request_mib=128,
            memory_limit_mib=16384,
            burst=ELASTIC_BURST,
        ),
    )
    path = tmp_path / "workstation.json"
    path.write_text(json.dumps(context.document()), encoding="utf-8")

    restored = detect({"WORKSTATION_CONTEXT_FILE": str(path)}, home=tmp_path)

    assert restored == context
    assert restored.access == {"factory_host": "available", "github": "available"}


def test_explicit_environment_identity_still_wins_over_the_installed_file(tmp_path):
    path = tmp_path / "workstation.json"
    path.write_text(json.dumps(WorkstationContext(kind="modal-vm-sandbox").document()), encoding="utf-8")

    detected = detect({
        "WORKSTATION_KIND": "openshell-sandbox",
        "WORKSTATION_CONTEXT_FILE": str(path),
    }, home=tmp_path)

    assert detected.kind == "openshell-sandbox"


def test_custom_environment_mapping_never_falls_back_to_the_host_context_file(tmp_path, monkeypatch):
    host_file = tmp_path / "host-workstation.json"
    host_file.write_text(json.dumps(WorkstationContext(kind="modal-vm-sandbox").document()), encoding="utf-8")
    monkeypatch.setattr("sandbox.workstation._context.DEFAULT_CONTEXT_PATH", host_file)

    detected = detect({}, home=tmp_path)

    assert detected.kind == "unknown"
    assert detected.unknown == ("workstation kind",)


def test_custom_environment_mapping_uses_only_an_explicit_missing_context_file_as_unknown(tmp_path, monkeypatch):
    host_file = tmp_path / "host-workstation.json"
    host_file.write_text(json.dumps(WorkstationContext(kind="modal-vm-sandbox").document()), encoding="utf-8")
    monkeypatch.setattr("sandbox.workstation._context.DEFAULT_CONTEXT_PATH", host_file)

    detected = detect({"WORKSTATION_CONTEXT_FILE": str(tmp_path / "missing.json")}, home=tmp_path)

    assert detected.kind == "unknown"


def test_access_survives_the_environment_contract():
    context = WorkstationContext(
        kind="modal-sandbox", backend="modal", isolation="gvisor",
        access={
            "github": "available",
            "factory_host": "none",
            "codex": "host-sign-in",
            "claude": "manual",
        },
    )
    restored = detect(context.environment(), home=Path("/tmp/nonexistent-home"))
    assert restored.access == {
        "github": "available",
        "factory_host": "none",
        "codex": "host-sign-in",
        "claude": "manual",
    }
