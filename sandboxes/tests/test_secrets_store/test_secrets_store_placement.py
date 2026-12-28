"""Prompt and script placement inside a sandbox at launch (ADR 0241)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from shared import secrets_placement as placement

pytestmark = pytest.mark.slow_sandbox


def _run(bundle: dict, home: Path, reserved: set[str] | None = None) -> placement.Placement:
    return placement.place(bundle, home, reserved or set())


def test_a_prompt_lands_in_each_instruction_file_inside_a_managed_block(tmp_path: Path) -> None:
    home = tmp_path / "home"
    _run({"prompts": {"review": "Review every diff for secrets."}}, home)

    for relative in placement.INSTRUCTION_FILES:
        text = (home / relative).read_text(encoding="utf-8")
        assert placement.PROMPT_BEGIN in text and placement.PROMPT_END in text
        assert "Review every diff for secrets." in text
        assert oct((home / relative).stat().st_mode & 0o777) == "0o600"


def test_placing_again_replaces_the_block_and_keeps_existing_instructions(tmp_path: Path) -> None:
    home = tmp_path / "home"
    target = home / ".claude" / "CLAUDE.md"
    target.parent.mkdir(parents=True)
    target.write_text("# My own notes\n\nKeep these.\n", encoding="utf-8")

    _run({"prompts": {"review": "First version."}}, home)
    _run({"prompts": {"review": "Second version."}}, home)

    text = target.read_text(encoding="utf-8")
    assert "Keep these." in text
    assert "First version." not in text and "Second version." in text
    assert text.count(placement.PROMPT_BEGIN) == 1


def test_an_empty_prompt_set_removes_the_block_only(tmp_path: Path) -> None:
    home = tmp_path / "home"
    target = home / ".codex" / "AGENTS.md"
    target.parent.mkdir(parents=True)
    target.write_text("Mine.\n", encoding="utf-8")
    _run({"prompts": {"review": "Temporary."}}, home)

    _run({"prompts": {}}, home)

    assert target.read_text(encoding="utf-8").strip() == "Mine."


def test_a_prompt_that_contains_the_block_marker_is_refused(tmp_path: Path) -> None:
    home = tmp_path / "home"
    report = _run({"prompts": {"tricky": f"text {placement.PROMPT_END} more"}}, home)

    assert report.prompts == [] and report.refused == ["prompt tricky"]
    assert not (home / ".claude" / "CLAUDE.md").exists()


def test_scripts_become_executables_on_path_once(tmp_path: Path) -> None:
    home = tmp_path / "home"
    bashrc = home / ".bashrc"
    home.mkdir()
    bashrc.write_text("export EDITOR=vi\n", encoding="utf-8")

    first = _run({"scripts": {"seed.sh": "#!/bin/sh\necho seed\n"}}, home)
    _run({"scripts": {"seed.sh": "#!/bin/sh\necho seed v2\n"}}, home)

    script = home / ".scripts" / "seed.sh"
    assert first.scripts == ["seed.sh"]
    assert oct(script.stat().st_mode & 0o777) == "0o755"
    assert "v2" in script.read_text(encoding="utf-8")
    line = placement.PATH_LINE.format(scripts=str(home / ".scripts"))
    assert bashrc.read_text(encoding="utf-8").splitlines().count(line) == 1


@pytest.mark.parametrize("name", ["../escape.sh", "nested/x.sh", "..", ".", "bad name"])
def test_unsafe_script_names_are_refused_before_anything_is_written(tmp_path: Path, name: str) -> None:
    home = tmp_path / "home"
    report = _run({"scripts": {name: "echo no\n"}}, home)

    assert report.scripts == [] and report.refused == [f"script {name}"]
    assert not (home / ".scripts").exists()
    assert not (tmp_path / "escape.sh").exists()


def test_a_script_never_shadows_a_command_the_image_provides(tmp_path: Path) -> None:
    home = tmp_path / "home"
    report = _run({"scripts": {"push-repo-env": "echo shadow\n"}}, home, reserved={"push-repo-env"})

    assert report.scripts == [] and report.refused == ["script push-repo-env"]
    assert not (home / ".scripts" / "push-repo-env").exists()


def test_the_repository_own_agents_file_is_never_written(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "AGENTS.md").write_text("Repo rules.\n", encoding="utf-8")
    cwd = os.getcwd()
    os.chdir(repo)
    try:
        _run({"prompts": {"review": "Sandbox only."}}, tmp_path / "home")
    finally:
        os.chdir(cwd)

    assert (repo / "AGENTS.md").read_text(encoding="utf-8") == "Repo rules.\n"


def test_main_reads_the_bundle_and_reports_names_not_values(monkeypatch, tmp_path: Path, capsys) -> None:
    import base64
    import json

    bundle = {"prompts": {"review": "Secret-looking text."}, "scripts": {"seed.sh": "echo s\n"}}
    monkeypatch.setenv("VAULT_ENV_BUNDLE_B64", base64.b64encode(json.dumps(bundle).encode("utf-8")).decode("ascii"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setattr(placement, "_reserved_commands", lambda: set())

    assert placement.main() == 0
    out = capsys.readouterr().out
    assert "review" in out and "seed.sh" in out
    assert "Secret-looking text." not in out
