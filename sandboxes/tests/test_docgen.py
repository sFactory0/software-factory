"""Tests for the generated-block helper: marker rewriting, drift detection and the CLI."""

from __future__ import annotations

from pathlib import Path

import pytest

import sandbox.docgen._generators as generators_module
from sandbox.agent_config._models import REGISTRY
from sandbox.docgen import Drift, Generator, apply_blocks, check_blocks, render_block_text
from sandbox.docgen.__main__ import main

pytestmark = pytest.mark.slow_sandbox

START = "<!-- generated:{name} - edit the registry, then run python -m sandbox.docgen -->"
END = "<!-- /generated:{name} -->"


def gen(path: str, name: str, body: str) -> Generator:
    return Generator(path, name, lambda: body)


def write(root: Path, rel: str, text: str) -> Path:
    target = root / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(text.encode("utf-8"))
    return target


def block(name: str, body: str) -> str:
    return f"{START.format(name=name)}\n{body}{END.format(name=name)}\n"


def test_replaces_block_body_and_keeps_markers(tmp_path):
    write(tmp_path, "doc.md", "# Title\n\n" + block("x", "old\n") + "\nafter\n")

    changed = apply_blocks(tmp_path, [gen("doc.md", "x", "new line")])

    assert changed == [Path("doc.md")]
    assert (tmp_path / "doc.md").read_text(encoding="utf-8") == "# Title\n\n" + block("x", "new line\n") + "\nafter\n"


def test_second_apply_changes_nothing(tmp_path):
    write(tmp_path, "doc.md", block("x", "stale\n"))
    generators = [gen("doc.md", "x", "fresh")]
    apply_blocks(tmp_path, generators)
    before = (tmp_path / "doc.md").read_bytes()

    assert apply_blocks(tmp_path, generators) == []
    assert (tmp_path / "doc.md").read_bytes() == before


def test_start_marker_is_rewritten_to_canonical_text(tmp_path):
    write(tmp_path, "doc.md", f"<!-- generated:x - some older hint -->\nold\n{END.format(name='x')}\n")

    render_out = render_block_text((tmp_path / "doc.md").read_text(encoding="utf-8"), "x", "body")

    assert render_out.splitlines()[0] == START.format(name="x")
    assert render_out == block("x", "body\n")


def test_text_outside_block_is_preserved_byte_for_byte(tmp_path):
    prefix = "Intro with trailing spaces   \r\n\r\n  indented\n"
    suffix = "\ttabbed tail\r\n\n"
    write(tmp_path, "doc.md", prefix + block("x", "old\n") + suffix)

    apply_blocks(tmp_path, [gen("doc.md", "x", "new")])

    assert (tmp_path / "doc.md").read_bytes() == (prefix + block("x", "new\n") + suffix).encode("utf-8")


def test_empty_body_leaves_markers_adjacent(tmp_path):
    write(tmp_path, "doc.md", block("x", "old\n"))

    apply_blocks(tmp_path, [gen("doc.md", "x", "\n\n")])

    assert (tmp_path / "doc.md").read_text(encoding="utf-8") == (
        f"{START.format(name='x')}\n{END.format(name='x')}\n"
    )


def test_two_blocks_in_one_file_are_both_replaced(tmp_path):
    write(tmp_path, "doc.md", block("a", "old a\n") + "between\n" + block("b", "old b\n"))

    apply_blocks(tmp_path, [gen("doc.md", "a", "new a"), gen("doc.md", "b", "new b")])

    assert (tmp_path / "doc.md").read_text(encoding="utf-8") == block("a", "new a\n") + "between\n" + block("b", "new b\n")


def test_two_generators_on_one_file_write_it_once(tmp_path, monkeypatch):
    write(tmp_path, "doc.md", block("a", "") + block("b", ""))
    real_open = Path.open
    writes: list[Path] = []

    def counting_open(self, mode="r", *args, **kwargs):
        if "w" in mode:
            writes.append(self)
        return real_open(self, mode, *args, **kwargs)

    monkeypatch.setattr(Path, "open", counting_open)

    changed = apply_blocks(tmp_path, [gen("doc.md", "a", "one"), gen("doc.md", "b", "two")])

    assert changed == [Path("doc.md")]
    assert writes == [tmp_path / "doc.md"]
    assert (tmp_path / "doc.md").read_text(encoding="utf-8") == block("a", "one\n") + block("b", "two\n")


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("# no blocks here\n", "missing-block"),
        (block("x", "a\n") + block("x", "b\n"), "duplicate-block"),
        (f"{START.format(name='x')}\nbody\n", "unterminated-block"),
        (f"{END.format(name='x')}\n", "unterminated-block"),
        (block("x", "old\n"), "stale"),
    ],
)
def test_check_reports_block_drift(tmp_path, text, reason):
    write(tmp_path, "doc.md", text)

    assert check_blocks(tmp_path, [gen("doc.md", "x", "current")]) == [Drift("doc.md", "x", reason)]


def test_check_reports_missing_file(tmp_path):
    assert check_blocks(tmp_path, [gen("absent.md", "x", "body")]) == [Drift("absent.md", "x", "missing-file")]


def test_drift_string_names_path_block_and_fix(tmp_path):
    drift = Drift("docs/reference/environment.md", "env-keys", "stale")

    assert str(drift) == "docs/reference/environment.md: env-keys: stale (run python -m sandbox.docgen)"


def test_check_never_writes(tmp_path):
    original = block("x", "old\n")
    write(tmp_path, "doc.md", original)

    drifts = check_blocks(tmp_path, [gen("doc.md", "x", "new")])

    assert drifts == [Drift("doc.md", "x", "stale")]
    assert (tmp_path / "doc.md").read_text(encoding="utf-8") == original


def test_apply_raises_and_writes_nothing_on_structural_problem(tmp_path):
    stale_text = block("a", "old\n")
    write(tmp_path, "good.md", stale_text)
    write(tmp_path, "broken.md", "no markers at all\n")

    with pytest.raises(ValueError, match="broken.md: x: missing-block"):
        apply_blocks(tmp_path, [gen("good.md", "a", "new"), gen("broken.md", "x", "body")])

    assert (tmp_path / "good.md").read_text(encoding="utf-8") == stale_text


@pytest.mark.parametrize("name", ["Bad_Name", "1abc", "", "has space", "UPPER"])
def test_invalid_block_name_raises(name):
    with pytest.raises(ValueError):
        Generator("doc.md", name, lambda: "")


def test_cli_check_returns_one_on_drift_and_zero_when_clean(tmp_path, monkeypatch, capsys):
    write(tmp_path, "doc.md", block("x", "old\n"))
    monkeypatch.setattr(generators_module, "GENERATORS", (gen("doc.md", "x", "new"),))

    assert main(["--check"], root=tmp_path) == 1
    assert "doc.md: x: stale" in capsys.readouterr().err

    apply_blocks(tmp_path)
    assert main(["--check"], root=tmp_path) == 0
    assert "generated blocks are current" in capsys.readouterr().out


def test_cli_apply_reports_updates_and_exits_two_on_structural_error(tmp_path, monkeypatch, capsys):
    write(tmp_path, "doc.md", block("x", "old\n"))
    monkeypatch.setattr(generators_module, "GENERATORS", (gen("doc.md", "x", "new"),))

    assert main([], root=tmp_path) == 0
    assert capsys.readouterr().out == "updated doc.md\n"

    write(tmp_path, "doc.md", "broken\n")
    assert main([], root=tmp_path) == 2
    assert "missing-block" in capsys.readouterr().err


def test_generated_blocks_are_current():
    repo_root = Path(__file__).resolve().parents[2]

    assert check_blocks(repo_root) == [], "generated doc blocks are stale; run python -m sandbox.docgen"


def test_orchestration_catalog_covers_registry_sections_and_fields():
    rendered = generators_module.render_orchestration_sections()

    for section in REGISTRY:
        assert f"**{section.title}** (`{section.name}`)" in rendered
        for field_name in section.model.model_fields:
            assert f"`{field_name}`" in rendered
    assert "`default_thread_env_mode`" in rendered
    assert "`driver_order`" in rendered
    assert "`favorites.*.provider`" in rendered
    assert "**Subagents**" not in rendered
    assert "force_subagent_model" not in rendered
