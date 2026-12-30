"""The Launch Option registry validates itself and agrees with the explicit models it is pinned to (ADR 0148, 0150)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from sandbox.apps._features import FEATURE_FLAGS, FeatureRequirements, SandboxFeatures
from sandbox.cli import create_parser
from sandbox.core import LaunchRequest, validate_launch_request
from sandbox.launch_options import (
    ADMIN_TOOLING,
    LAUNCH_OPTIONS,
    UNCONDITIONAL_EFFECTS,
    EnvVar,
    Tunnel,
    active_options,
    admin_tooling_defaults,
    apply_launch_options,
    launch_values,
    image_layers,
    option_error,
    render_launch_options_table,
    validate_options,
)
from startup_support import inlined_startup

STARTUP_SH = inlined_startup()
BY_NAME = {option.name: option for option in LAUNCH_OPTIONS}
# LaunchRequest fields that describe the target or the Sign-in selection, not a Launch Option.
TARGET_FIELDS = {"sign_ins", "repo", "testing", "github_branch", "name", "from_snapshot", "snapshot_has_t3"}
# Command line arguments that are not Launch Options and stay written in cli.py.
WRITTEN_FLAGS = {
    "--remote", "--endpoint-url", "--snapshot", "--from-snapshot", "--snapshot-ttl", "--snapshot-timeout",
    "--terminate", "--name", "--github-branch", "--repo", "--testing", "--test", "--no-ssh-config",
}


def _with(target, **changes):
    """The shipped table with one entry changed."""
    return tuple(replace(o, **changes) if o.name == target else o for o in LAUNCH_OPTIONS)


def _add(option):
    return (*LAUNCH_OPTIONS, option)


def test_the_admin_tooling_names_are_real_switches():
    assert set(ADMIN_TOOLING) <= set(BY_NAME)
    for name in ADMIN_TOOLING:
        assert BY_NAME[name].kind == "switch"
        assert BY_NAME[name].default is False


@pytest.mark.parametrize(("admin", "expected"), [(True, True), (False, False)])
def test_admin_tooling_defaults_follow_the_admin_flag(admin, expected):
    assert admin_tooling_defaults(admin) == {"modal": expected, "sops": expected}


def test_the_admin_launch_option_declaration():
    option = BY_NAME["admin"]
    assert option.flag == "--admin" and option.kind == "switch" and option.default is False
    assert option.env == (EnvVar("ADMIN_SANDBOX", "1"),)
    dashboard = option.dashboard
    assert dashboard is not None
    assert dashboard.label == "Is this admin sandbox?"
    assert dashboard.fresh == "editable" and dashboard.fresh_default is True
    assert dashboard.fresh_scope == "all" and dashboard.backends == ()
    assert dashboard.snapshot == "readonly" and dashboard.retained is True


@pytest.mark.parametrize(
    ("table", "message"),
    [
        (_add(BY_NAME["vm"]), "duplicate name"),
        (_with("react_native", name="other"), "does not match its name"),
        (_with("xfce", implies=("nope",)), "unknown option 'nope'"),
        (_with("xfce", env=(EnvVar("X", option="nope"),)), "unknown option 'nope'"),
        (_with("xfce", tunnel=Tunnel("nope", 1)), "unknown option 'nope'"),
        (_with("xfce", hook="nope"), "unknown hook 'nope'"),
        (_with("xfce", env=(EnvVar("X"),)), "exactly one source"),
        (_with("modal", aliases=("--sops",)), "duplicate flag"),
        (_with("sops", match_rank=1), "duplicate match_rank"),
        (_with("xfce", tunnel=Tunnel("xfce_port", 3)), "duplicate tunnel rank"),
        (_with("vm", help=""), "help text and doc are required"),
        (_with("vm", doc=""), "help text and doc are required"),
        (_with("vm", kind="flag"), "kind must be"),
    ],
)
def test_a_bad_table_fails_loudly(table, message):
    with pytest.raises(ValueError, match=message):
        validate_options(table)


# --- agreement with the explicit models ---------------------------------------------------------


def test_registry_names_are_the_launch_request_fields_that_are_options():
    assert {option.name for option in LAUNCH_OPTIONS} == set(LaunchRequest.model_fields) - TARGET_FIELDS


def test_registry_defaults_are_the_launch_request_defaults():
    for option in LAUNCH_OPTIONS:
        assert LaunchRequest.model_fields[option.name].default == option.default, option.name


def test_feature_flags_are_the_matched_options():
    matched = {option.feature_name for option in LAUNCH_OPTIONS if option.matched}
    assert set(FEATURE_FLAGS) == matched
    assert len(FEATURE_FLAGS) == len(matched)


def _bool_fields(model) -> set[str]:
    return {name for name, field in model.model_fields.items() if field.annotation is bool}


def test_the_feature_models_hold_one_boolean_per_matched_option():
    for model in (SandboxFeatures, FeatureRequirements):
        assert _bool_fields(model) - {"t3", "testing", "browser", "t3_persist"} == set(FEATURE_FLAGS), model.__name__
    assert {"t3", "testing"} <= _bool_fields(SandboxFeatures) and "t3" not in BY_NAME


def test_every_command_line_launch_flag_comes_from_the_registry():
    parser = create_parser()
    actions = {s: action for action in parser._actions for s in action.option_strings}
    for option in LAUNCH_OPTIONS:
        for flag in option.flags:
            assert actions[flag].dest == option.name
            assert actions[flag].default == option.default
            assert actions[flag].help == option.help
    registered = {flag for option in LAUNCH_OPTIONS for flag in option.flags}
    others = {s for s in actions if s.startswith("--") and s != "--help"} - registered
    assert others == WRITTEN_FLAGS


def test_every_enable_variable_the_registry_sets_is_read_by_startup_sh():
    startup = STARTUP_SH.read_text()
    declared = {var.name for option in (*LAUNCH_OPTIONS, *UNCONDITIONAL_EFFECTS) for var in option.env if var.name.startswith("ENABLE_")}
    assert declared >= {"ENABLE_T3", "ENABLE_XFCE", "ENABLE_REACT_NATIVE", "ENABLE_MODAL", "ENABLE_SOPS", "ENABLE_BROWSER"}
    assert [name for name in sorted(declared) if name not in startup] == []


def test_implication_agrees_with_the_image_builder_and_the_request_check():
    assert {effect.name for effect in UNCONDITIONAL_EFFECTS} == {"t3", "browser"}
    assert {"t3_opencode", "t3_runtime"} <= image_layers(())
    assert "browser" not in image_layers(())  # the browser effect sets ENABLE_BROWSER; Playwright is ADR 0231's image
    req = LaunchRequest(name="n", xfce=True)
    validate_launch_request(req)
    assert req.vm is True


# --- interpreters ---------------------------------------------------------------------------------


def _values(**overrides):
    return {**{o.name: o.default for o in LAUNCH_OPTIONS}, **overrides}


def test_apply_sets_plain_environment_ports_and_runs_hooks():
    effects = apply_launch_options({**_values(react_native=True, no_cloudflare=True), "instance_name": "box"})
    assert effects.env["ENABLE_T3"] == "1" and effects.env["T3_SSH_HOST"] == "box"
    assert effects.env["ENABLE_BROWSER"] == "1" and effects.env["ENABLE_CLOUDFLARE"] == "0"
    assert effects.encrypted_ports == [3775, 8081]  # T3 Code, then Metro
    assert effects.t3_persist is True and effects.memory_gb is None
    assert apply_launch_options({**_values(), "testing": True}).t3_persist is True
    assert apply_launch_options(_values(admin=True)).env["ADMIN_SANDBOX"] == "1"
    assert "ADMIN_SANDBOX" not in apply_launch_options(_values()).env


def test_an_unset_option_with_a_variable_leaves_it_out():
    assert "XFCE_PASSWORD" not in apply_launch_options(_values(xfce=True)).env
    assert apply_launch_options(_values(xfce=True, xfce_password="pw")).env["XFCE_PASSWORD"] == "pw"
    assert apply_launch_options(_values(xfce=True)).encrypted_ports == [3775]  # unconditional T3 tunnel


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"memory": 2}, "--memory must be positive GB and can only be used with --vm."),
        ({"memory": 2, "xfce": True}, None),
    ],
)
def test_option_error_names_the_first_problem(overrides, message):
    assert option_error(_values(**overrides)) == message


def test_the_command_line_leaves_options_with_their_own_message_to_the_request_check():
    assert option_error(_values(memory=2), command_line=True) is None
    assert option_error(_values(xfce=True), command_line=True) is None


def test_launch_values_read_defaults_for_missing_attributes():
    class Partial:
        vm = True

    values = launch_values(Partial())
    assert values["vm"] is True and set(values) == set(BY_NAME)


def test_the_docs_table_keeps_the_reference_columns_and_wording():
    table = render_launch_options_table().splitlines()
    assert table[0] == "| Flag | Type | Default | Description |"
    assert all("--t3" not in row and "--browser" not in row for row in table)
    assert "| `--vm` | flag | `False` | Provision a Linux VM Sandbox with Docker daemon instead of standard container. |" in table
    assert len(table) == 2 + len(LAUNCH_OPTIONS)


def test_active_options_only_contains_launch_options():
    assert active_options(_values()) == frozenset()
    assert active_options(_values(xfce=True)) == {"xfce", "vm"}


def test_volumes_are_listed_by_mount_path_gradle_only():
    effects = apply_launch_options(_values(react_native=True))
    assert list(effects.volumes) == ["/root/.gradle/caches", "/root/.gradle/wrapper"]


def test_retained_launch_configuration_matches_registry_and_cli_tracks_explicit_flags():
    from sandbox.cli import create_parser
    from sandbox.launch_options import (
        ADMIN_TOOLING,
        LAUNCH_OPTIONS,
        RETAINED_OPTION_NAMES,
        SandboxLaunchConfiguration,
        explicit_cli_fields,
    )

    retained_fields = tuple(SandboxLaunchConfiguration.model_fields)
    for name in RETAINED_OPTION_NAMES:
        assert name in retained_fields
    assert set(retained_fields) == {*RETAINED_OPTION_NAMES, "testing", "repo", "github_branch"}
    for tool in ADMIN_TOOLING:
        option = next(opt for opt in LAUNCH_OPTIONS if opt.name == tool)
        assert option.dashboard is not None
        assert option.dashboard.fresh == "hidden"
        assert option.dashboard.snapshot == "readonly"

    parser = create_parser()
    args = parser.parse_args(["--from-snapshot", "im-1", "--vm", "--profile", "work"])
    assert vars(args)["sops"] is False
    explicit = explicit_cli_fields(args)
    assert explicit is not None
    assert {"from_snapshot", "vm", "profile"} <= explicit
    assert "sops" not in explicit
    assert "modal" not in explicit
    assert "admin" not in explicit
    assert vars(args)["admin"] is False
    admin_args = parser.parse_args(["--name", "box", "--admin"])
    assert vars(admin_args)["admin"] is True
    assert "admin" in (explicit_cli_fields(admin_args) or frozenset())
