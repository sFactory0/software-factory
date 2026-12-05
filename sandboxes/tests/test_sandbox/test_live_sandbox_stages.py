"""The live verifier's startup-stage option table stays complete and wired to the stage scripts."""

import pytest

from scripts import test_live_sandbox as live


def parsed(*args: str):
    return live.select_stages(live.create_parser().parse_args(args))


def test_every_stage_has_one_option_one_environment_and_one_check():
    names = [name for name, _label, _help in live.STAGE_OPTIONS]
    assert len(names) == len(set(names))
    assert set(names) == set(live.STAGE_ENV) == set(live.STAGE_CHECKS)


@pytest.mark.parametrize("dest", [name for name, _label, _help in live.STAGE_OPTIONS])
def test_the_parser_accepts_each_stage_flag(dest):
    args = parsed(f"--{dest.replace('_', '-')}")
    assert getattr(args, dest) is True
    assert live.stage_environment(args) == live.STAGE_ENV[dest]


def test_all_stages_selects_every_stage_exactly_once_and_implies_a_vm():
    args = parsed("--all-stages")
    assert all(getattr(args, name) for name, _label, _help in live.STAGE_OPTIONS)
    assert live.resolve_vm(args) is True
    assert live.resolve_vm(parsed("--xfce")) is True
    assert live.resolve_vm(parsed()) is False


def test_the_stage_environment_is_the_variables_the_startup_scripts_read():
    env = live.stage_environment(parsed("--t3", "--react-native", "--sops"))
    assert env == {
        "ENABLE_T3": "1",
        "T3_PORT": str(live.DEFAULT_T3_PORT),
        "ENABLE_REACT_NATIVE": "1",
        "METRO_PORT": str(live.DEFAULT_METRO_PORT),
        "ENABLE_SOPS": "1",
    }


def test_stage_credentials_are_required_and_named_without_a_value(monkeypatch):
    monkeypatch.setattr(live, "factory_value", lambda name: "")
    assert live.missing_stage_inputs(parsed("--sops", "--cloudflare-tunnel")) == [
        "AGE_PRIVATE_KEY",
        "CLOUDFLARE_TUNNEL_TOKEN",
    ]
    monkeypatch.setattr(live, "factory_value", lambda name: "configured")
    assert live.missing_stage_inputs(parsed("--all-stages")) == []


def test_the_modal_check_reads_the_cloned_repository_venv():
    _label, check = live.STAGE_CHECKS["modal"]
    assert "$TARGET_DIR/.venv/bin/modal" in check
