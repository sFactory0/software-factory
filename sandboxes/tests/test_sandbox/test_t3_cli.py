"""CLI contracts for unconditional T3 Code provisioning."""

import pytest

from sandbox.core import LaunchRequest, validate_launch_request


def test_fixed_t3_port_conflicts_with_metro_port():
    with pytest.raises(ValueError, match="must differ"):
        validate_launch_request(LaunchRequest(name="box", react_native=True, metro_port=3775))


def test_legacy_launch_request_fields_are_ignored_when_loading():
    request = LaunchRequest.model_validate({
        "name": "box", "t3": False, "t3_port": 4100, "t3_ssh_host": "old-name",
        "t3_usage_volume": "old-volume", "no_t3_persist": True, "browser": False,
    })
    assert request.name == "box"
    assert not ({"t3", "t3_port", "t3_ssh_host", "t3_usage_volume", "no_t3_persist", "browser"}
                & set(request.model_fields_set))
