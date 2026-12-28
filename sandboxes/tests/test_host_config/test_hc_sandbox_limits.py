"""Sandbox resource limits saved under Host Defaults reach the launch of their own sandbox type (Host Defaults).

Each sandbox type keeps its own CPU and memory. Modal keeps its fixed request minimums; an unset OpenShell limit adds no
flag; a Docker Cloud size names one supported CPU and memory pair.
"""

from unittest.mock import MagicMock, patch

import pytest

from sandbox.core import LaunchRequest
from sandbox.host_config import (
    HostConfig, Rejected, SandboxLimits, modal_limits, modal_resource_kwargs, sandbox_limits, workstation_resources,
)
from sandbox.host_config._registry import DOCKER_CLOUD_SIZES, REGISTRY
from sandbox.host_config._transfer import exportable_keys
from sandbox.launcher import SandboxLauncher
from sandbox.openshell._scripts import limit_flags

pytestmark = pytest.mark.slow_sandbox


def test_each_sandbox_type_starts_with_its_built_in_limits():
    assert sandbox_limits("modal-gvisor") == SandboxLimits(cpu=8, memory_mib=16384)
    assert sandbox_limits("modal-vm") == SandboxLimits(cpu=8, memory_mib=16384)
    assert sandbox_limits("openshell") == SandboxLimits(cpu=None, memory_mib=None)
    assert sandbox_limits("docker-cloud") == SandboxLimits(cpu=4, memory_mib=8192, size="medium")


def test_a_saved_limit_changes_only_its_own_sandbox_type():
    HostConfig().save("modal_vm_cpu_limit", "6")
    HostConfig().save("modal_vm_memory_limit_gib", "24")
    assert sandbox_limits("modal-vm") == SandboxLimits(cpu=6, memory_mib=24576)
    assert sandbox_limits("modal-gvisor") == SandboxLimits(cpu=8, memory_mib=16384)


def test_removing_a_saved_openshell_limit_returns_to_the_device_default():
    config = HostConfig()
    config.save("openshell_cpu_limit", "4")
    assert sandbox_limits("openshell").cpu == 4
    config.remove("openshell_cpu_limit")
    assert sandbox_limits("openshell").cpu is None


def test_a_saved_docker_size_sets_the_pair_it_names():
    HostConfig().save("docker_cloud_size", "xl")
    assert sandbox_limits("docker-cloud") == SandboxLimits(cpu=16, memory_mib=32768, size="xl")


def test_modal_keeps_its_request_minimums_and_uses_the_saved_limits_as_hard_limits():
    assert modal_resource_kwargs(modal_limits(vm=False)) == {"cpu": (0.125, 8.0), "memory": (128, 16384)}
    HostConfig().save("modal_gvisor_cpu_limit", "2")
    assert modal_resource_kwargs(modal_limits(vm=False))["cpu"] == (0.125, 2.0)
    assert modal_resource_kwargs(modal_limits(vm=True))["cpu"] == (0.125, 8.0)


def test_a_modal_launch_reports_the_same_limits_it_is_created_with():
    HostConfig().save("modal_vm_cpu_limit", "6")
    HostConfig().save("modal_vm_memory_limit_gib", "12")
    limits = modal_limits(vm=True)
    kwargs = modal_resource_kwargs(limits)
    resources = workstation_resources(limits, backend="modal").document()
    assert (kwargs["cpu"], kwargs["memory"]) == ((0.125, 6.0), (128, 12288))
    assert resources["cpu"] == {"request": 0.125, "limit": 6}
    assert resources["memory"] == {"request_mib": 128, "limit_mib": 12288}
    assert "elastically" in resources["burst"]


def test_a_launch_without_a_configured_modal_limit_is_refused_before_it_is_created(monkeypatch):
    from sandbox.host_config import _sandbox_resources

    monkeypatch.setattr(_sandbox_resources, "sandbox_limits", lambda sandbox_type: SandboxLimits(cpu=None, memory_mib=None))
    with pytest.raises(ValueError, match="Modal sandbox limits are not configured"):
        modal_limits(vm=False)


@pytest.mark.parametrize("value", ["0", "1025", "2.5", "eight", "-1", ""])
def test_a_cpu_limit_must_be_a_whole_number_of_cores(value):
    with pytest.raises(Rejected):
        HostConfig().save("modal_vm_cpu_limit", value)


@pytest.mark.parametrize("value", ["0", "1025", "16GiB", "1.5"])
def test_a_memory_limit_must_be_a_whole_number_of_gib(value):
    with pytest.raises(Rejected):
        HostConfig().save("openshell_memory_limit_gib", value)


def test_a_docker_size_must_be_one_of_the_supported_sizes():
    with pytest.raises(Rejected, match="Choose one of: micro, small, medium, large, xl"):
        HostConfig().save("docker_cloud_size", "huge")


def test_the_docker_size_choices_are_the_supported_pairs_in_order():
    key = REGISTRY.get("docker_cloud_size")
    assert key.default == "medium"
    assert [value for value, _ in key.choices] == [name for name, _, _ in DOCKER_CLOUD_SIZES]
    assert dict(key.choices)["small"] == "2 CPU, 4 GiB (small)"
    assert dict(key.choices)["medium"] == "4 CPU, 8 GiB (medium)"


def test_the_settings_view_says_which_sandbox_type_each_limit_belongs_to():
    view = {item["key"]: item for item in HostConfig().view_all()["settings"]}
    assert view["modal_vm_cpu_limit"]["sandbox_type"] == "modal-vm"
    assert view["modal_vm_cpu_limit"]["value"] == "8"
    assert view["openshell_cpu_limit"]["value"] is None
    assert view["docker_cloud_size"]["value"] == "medium"
    assert view["docker_cloud_size"]["source"] == "default"
    assert view["docker_cloud_size"]["options"][1] == {"value": "small", "label": "2 CPU, 4 GiB (small)"}
    assert view["docker_cloud_size"]["options"][2] == {"value": "medium", "label": "4 CPU, 8 GiB (medium)"}
    assert view["git_name"]["sandbox_type"] is None
    assert view["git_name"]["options"] == []


def test_saved_limits_travel_with_a_settings_export():
    names = {key.name for key in exportable_keys(HostConfig())}
    assert {
        "modal_gvisor_cpu_limit", "modal_gvisor_memory_limit_gib", "modal_vm_cpu_limit", "modal_vm_memory_limit_gib",
        "openshell_cpu_limit", "openshell_memory_limit_gib", "docker_cloud_size",
    } <= names


def test_an_openshell_limit_flag_follows_the_saved_value_and_an_unset_limit_adds_none():
    assert limit_flags(SandboxLimits(cpu=None, memory_mib=None)) == ""
    assert limit_flags(SandboxLimits(cpu=4, memory_mib=8192)) == "--cpu 4 --memory 8192Mi"
    assert limit_flags(SandboxLimits(cpu=4, memory_mib=None)) == "--cpu 4"


@patch("modal.Sandbox.create")
@patch("modal.App.lookup")
def test_a_modal_vm_launch_is_created_at_the_saved_limits(mock_lookup, mock_create):
    mock_sandbox = MagicMock()
    mock_sandbox.object_id = "sb-limits"
    mock_sandbox.poll.return_value = None
    mock_sandbox.tunnels.return_value = {}
    mock_create.return_value = mock_sandbox
    HostConfig().save("modal_vm_cpu_limit", "6")
    HostConfig().save("modal_vm_memory_limit_gib", "24")
    launcher = SandboxLauncher(build_image_fn=MagicMock(), load_pubkey_fn=MagicMock(return_value="key"))

    launcher.launch(LaunchRequest(name="limits-vm", vm=True), register_ssh_config=False)

    kwargs = mock_create.call_args.kwargs
    assert kwargs["runtime"] == "vm"
    assert (kwargs["cpu"], kwargs["memory"]) == ((0.125, 6.0), (128, 24576))
    # The Workstation Context of the same launch reports the limits the sandbox was created with (ADR 0189).
    assert kwargs["env"]["WORKSTATION_CPU_LIMIT"] == "6"
    assert kwargs["env"]["WORKSTATION_MEMORY_LIMIT_MIB"] == "24576"
    assert kwargs["env"]["WORKSTATION_CPU_REQUEST"] == "0.125"
    assert kwargs["env"]["WORKSTATION_MEMORY_REQUEST_MIB"] == "128"
    assert "elastically" in kwargs["env"]["WORKSTATION_BURST"]
