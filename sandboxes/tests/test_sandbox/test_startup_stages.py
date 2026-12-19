"""The startup stages are declared once in the Launch Option registry and agree with `shared/startup.d` (ADR 0150)."""

import dataclasses
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from sandbox.launch_options import (
    LAUNCH_OPTIONS, STARTUP_PHASES, UNCONDITIONAL_EFFECTS, Stage, check_stage_files, startup_stage_files,
    startup_stages, validate_options,
)
from shared.image import LOCAL_STARTUP_SCRIPT, LOCAL_STARTUP_STAGES_DIR
from sandbox.launch_options._validate import validate_stage_files

BY_NAME = {option.name: option for option in (*LAUNCH_OPTIONS, *UNCONDITIONAL_EFFECTS)}
BASH = shutil.which("bash")
GUARD = re.compile(r'if \[ "\$\{(?P<var>ENABLE_[A-Z_0-9]+):-[01]?\}" (=|!=) "[01]" \]')

EXPECTED_ORDER = [
    "daemons/10-cloudflare-tunnel.sh",
    "daemons/20-docker.sh",
    "tooling/10-t3-profile.sh",
    "tooling/20-react-native.sh",
    "tooling/30-modal.sh",
    "tooling/40-browser.sh",
    "tooling/50-t3-inspector.sh",
    "tooling/60-cloudflare-inspector.sh",
    "tooling/70-xfce-inspector.sh",
    "credentials/10-sops.sh",
    "services/10-xfce-desktop.sh",
    "services/20-t3-server.sh",
]


def test_phases_are_declared_once_in_the_order_the_script_runs_them():
    assert [phase.name for phase in STARTUP_PHASES] == ["daemons", "tooling", "credentials", "services"]
    assert all(phase.summary for phase in STARTUP_PHASES)


def test_stage_scripts_run_in_phase_then_rank_order():
    assert [stage.path for stage, _ in startup_stages()] == EXPECTED_ORDER
    assert [path.relative_to(LOCAL_STARTUP_STAGES_DIR).as_posix() for path in startup_stage_files()] == EXPECTED_ORDER


def test_file_order_within_a_phase_is_rank_order():
    for phase in STARTUP_PHASES:
        names = sorted(path.name for path in (LOCAL_STARTUP_STAGES_DIR / phase.name).glob("*.sh"))
        assert names == [stage.filename for stage, _ in startup_stages() if stage.phase == phase.name]


def test_startup_d_holds_exactly_the_declared_stage_scripts():
    check_stage_files()
    assert sorted(path.name for path in LOCAL_STARTUP_STAGES_DIR.iterdir()) == sorted(p.name for p in STARTUP_PHASES)


def test_each_stage_guards_itself_on_an_enable_variable_its_option_sets():
    for stage, option in startup_stages():
        text = (LOCAL_STARTUP_STAGES_DIR / stage.path).read_text(encoding="utf-8")
        first = next(line for line in text.splitlines() if line and not line.startswith("#"))
        guard = GUARD.match(first)
        assert guard, f"{stage.path} does not start with an ENABLE_ guard: {first!r}"
        assert guard["var"] in {var.name for var in option.env}, f"{stage.path} guards on {guard['var']}"


def test_every_option_with_an_enable_variable_has_a_stage():
    for option in (*LAUNCH_OPTIONS, *UNCONDITIONAL_EFFECTS):
        sets_enable = any(var.name.startswith("ENABLE_") for var in option.env)
        assert bool(option.stage) is sets_enable, option.name


def test_t3_code_owns_three_stages_in_two_phases():
    assert [(stage.phase, stage.name) for stage in BY_NAME["t3"].stage] == [
        ("tooling", "t3-profile"), ("tooling", "t3-inspector"), ("services", "t3-server"),
    ]


# --- self-validation ---------------------------------------------------------------------------------------------


def _with(name: str, **changes) -> list:
    return [dataclasses.replace(option, **changes) if option.name == name else option for option in LAUNCH_OPTIONS]


@pytest.mark.parametrize("stage, message", [
    (Stage("nowhere", "docker", 20), "unknown phase"),
    (Stage("daemons", "docker", 10), "rank"),
    (Stage("daemons", "cloudflare-tunnel", 20), "name"),
    (Stage("daemons", "Docker", 20), "bad stage name"),
    (Stage("daemons", "docker", 100), "bad stage name"),
])
def test_a_bad_stage_is_rejected(stage, message):
    with pytest.raises(ValueError, match=message):
        validate_options(_with("vm", stage=(stage,)))


def test_a_phase_without_a_stage_is_rejected():
    with pytest.raises(ValueError, match="phase 'credentials' has no stage"):
        validate_options(_with("sops", stage=()))


def test_stage_files_must_match_the_table(tmp_path):
    shutil.copytree(LOCAL_STARTUP_STAGES_DIR, tmp_path / "startup.d")
    stages = tmp_path / "startup.d"
    validate_stage_files((*LAUNCH_OPTIONS, *UNCONDITIONAL_EFFECTS), stages)
    (stages / "tooling" / "20-react-native.sh").unlink()
    with pytest.raises(ValueError, match="tooling/20-react-native.sh is missing"):
        validate_stage_files((*LAUNCH_OPTIONS, *UNCONDITIONAL_EFFECTS), stages)
    shutil.copy(LOCAL_STARTUP_STAGES_DIR / "tooling" / "20-react-native.sh", stages / "tooling" / "20-react-native.sh")
    (stages / "tooling" / "25-extra.sh").write_text("true\n")
    with pytest.raises(ValueError, match="no launch option declares"):
        validate_stage_files((*LAUNCH_OPTIONS, *UNCONDITIONAL_EFFECTS), stages)


# --- bash syntax -------------------------------------------------------------------------------------------------


@pytest.mark.skipif(BASH is None, reason="bash is not installed, so the startup scripts cannot be syntax-checked")
@pytest.mark.parametrize("script", [LOCAL_STARTUP_SCRIPT, *startup_stage_files()], ids=lambda path: Path(path).name)
def test_scripts_are_valid_bash(script):
    result = subprocess.run([BASH, "-n", str(script)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


@pytest.mark.skipif(BASH is None, reason="bash is not installed, so the startup scripts cannot be run")
@pytest.mark.parametrize("staging_key, expected", [("AGE-TEST-STAGING", True), ("", False)])
def test_sops_stage_adds_staging_identity_without_replacing_or_persisting_it(tmp_path, staging_key, expected):
    stage = LOCAL_STARTUP_STAGES_DIR / "credentials" / "10-sops.sh"
    home = tmp_path / "home"
    (home / ".config" / "sops" / "age").mkdir(parents=True)
    (home / ".config" / "sops" / "age" / "keys.txt").write_text("AGE-TEST-DEFAULT\n")
    (home / ".bashrc").touch()
    (tmp_path / "environment").touch()
    (tmp_path / "profile.d").mkdir()
    script = stage.read_text(encoding="utf-8")
    script = script.replace("/etc/environment", str(tmp_path / "environment"))
    script = script.replace("/etc/profile.d", str(tmp_path / "profile.d"))
    script = script.replace('/root/.config/sops/age/keys.txt', str(home / ".config" / "sops" / "age" / "keys.txt"))
    for _ in range(2):  # a second run, as on a restart, must not append the staging identity again
        result = subprocess.run(
            [BASH, "-c", script],
            env={"PATH": str(Path(BASH).parent), "HOME": str(home), "ENABLE_SOPS": "1",
                 "AGE_PRIVATE_KEY": "AGE-TEST-DEFAULT", "STAGING_AGE_PRIVATE_KEY": staging_key},
            capture_output=True, text=True, check=False,
        )
        assert result.returncode == 0, result.stderr
    identities = (home / ".config" / "sops" / "age" / "keys.txt").read_text().splitlines()
    assert identities == ["AGE-TEST-DEFAULT", *( ["AGE-TEST-STAGING"] if expected else [])]
    persisted = "\n".join((home / ".bashrc").read_text().splitlines()) + "\n"
    persisted += (tmp_path / "environment").read_text()
    persisted += (tmp_path / "profile.d" / "sops.sh").read_text()
    assert "AGE-TEST-DEFAULT" in persisted
    assert "AGE-TEST-STAGING" not in persisted
    assert "AGE-TEST-STAGING" not in result.stdout


@pytest.mark.skipif(BASH is None, reason="bash is not installed, so the startup scripts cannot be run")
def test_sops_stage_does_not_claim_a_key_file_when_no_age_key_reaches_the_sandbox(tmp_path):
    """ADR 0208: a project sandbox has no age key, so the stage must not say a key file was retained."""
    stage = LOCAL_STARTUP_STAGES_DIR / "credentials" / "10-sops.sh"
    home = tmp_path / "home"
    home.mkdir()
    (home / ".bashrc").touch()
    (tmp_path / "environment").touch()
    (tmp_path / "profile.d").mkdir()
    (tmp_path / "bin").mkdir()
    script = stage.read_text(encoding="utf-8")
    script = script.replace("/etc/environment", str(tmp_path / "environment"))
    script = script.replace("/etc/profile.d", str(tmp_path / "profile.d"))
    script = script.replace("/usr/local/bin", str(tmp_path / "bin"))
    script = script.replace("/root/.config/sops/age/keys.txt", str(home / ".config" / "sops" / "age" / "keys.txt"))
    result = subprocess.run(
        [BASH, "-c", script],
        env={"PATH": str(Path(BASH).parent), "HOME": str(home), "ENABLE_SOPS": "1"},
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "retained in sandbox" not in result.stdout
    assert "holds no age key file" in result.stdout
    assert not (home / ".config" / "sops" / "age" / "keys.txt").exists()


@pytest.mark.skipif(BASH is None, reason="bash is not installed, so the startup scripts cannot be run")
@pytest.mark.parametrize("auth_exit", [0, 1])
def test_t3_inspector_omits_the_token_line_and_keeps_account_and_scopes(tmp_path, auth_exit):
    """#642 / ADR 0039: check-t3 filters Token: from gh auth status without hiding account or Token scopes."""
    stage = LOCAL_STARTUP_STAGES_DIR / "tooling" / "50-t3-inspector.sh"
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    check_script = tmp_path / "check-t3"
    fake_gh = fake_bin / "gh"
    fake_gh.write_text(
        "#!/usr/bin/env bash\n"
        'if [ "${1:-}" = "--version" ]; then echo "gh version 2.97.0"; exit 0; fi\n'
        'if [ "${1:-}" = "auth" ] && [ "${2:-}" = "status" ]; then\n'
        "    cat <<'GH'\n"
        "github.com\n"
        "  ✓ Logged in to github.com account octocat (keyring)\n"
        "  - Token: ghs_secret_token_material\n"
        "  - Token scopes: 'gist', 'read:org', 'repo'\n"
        "GH\n"
        f"    exit {auth_exit}\n"
        "fi\n"
        "exit 0\n",
        encoding="utf-8",
    )
    fake_gh.chmod(0o755)
    home = tmp_path / "home"
    home.mkdir()
    script = stage.read_text(encoding="utf-8")
    script = script.replace("/usr/local/bin/check-t3", str(check_script))
    script = script.replace("/usr/local/bin/t3-usage-sync", str(tmp_path / "missing" / "t3-usage-sync"))
    script = script.replace("/root/", f"{home}/")
    env = {"PATH": f"{fake_bin}:{Path(BASH).parent}:/usr/bin:/bin", "ENABLE_T3": "1"}
    generated = subprocess.run([BASH, "-c", script], env=env, capture_output=True, text=True, check=False)
    assert generated.returncode == 0, generated.stderr
    assert check_script.is_file()
    result = subprocess.run([BASH, str(check_script)], env=env, capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr
    emitted = result.stdout + result.stderr
    assert "octocat" in emitted
    assert "Token scopes: 'gist', 'read:org', 'repo'" in emitted
    assert "Token:" not in emitted
    assert "ghs_secret_token_material" not in emitted
    assert "=== T3 Public URL ===" in emitted


# --- sourcing from a function --------------------------------------------------------------------------------------

HEREDOC = re.compile(r"<<-?\s*'?(?P<tag>\w+)'?")
POSITIONAL = re.compile(r"\$(?:\d|[@#*]|\{\d)|\bset --|(?<![\w/.-])(?:shift|local|declare|typeset|return)(?![\w/.-])")


def _outside_heredocs(text: str) -> list[str]:
    kept, tag = [], None
    for line in text.splitlines():
        if tag is None:
            kept.append(line)
            opened = HEREDOC.search(line)
            tag = opened["tag"] if opened else None
        elif line == tag:
            tag = None
    return kept


@pytest.mark.parametrize("stage", startup_stage_files(), ids=lambda path: path.name)
def test_stage_scripts_do_not_depend_on_being_sourced_at_top_level(stage):
    """`run_startup_phase` sources them inside a function, where `$1` is the phase name and `local` is scoped.
    Heredocs and single-quoted snippets (python, awk) are skipped, so only shell code is checked: no positional
    parameters, `shift`, `local`, `declare`, `typeset` or `return`."""
    shell = "\n".join(line for line in _outside_heredocs(stage.read_text(encoding="utf-8")) if not line.lstrip().startswith("#"))
    shell = re.sub(r"'[^']*'", "''", shell)  # python and awk snippets are single-quoted
    assert POSITIONAL.findall(shell) == [], stage.name
