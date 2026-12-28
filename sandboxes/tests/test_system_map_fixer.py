"""The on-demand fixer appends the ADRs that amend each entry's citations, to closure, and edits nothing else.

The synthetic trees write single-line flow lists, the layout of the repository's System Map, so the fixer edits them
the way it edits the repository's own files.
"""

from pathlib import Path
import shutil

import yaml

from system_map_validator import build_tree, check_system_map, find_entry, valid_model
from system_map_validator.fixer import fix_amended_by, main
import pytest

pytestmark = pytest.mark.slow_sandbox

ROOT = Path(__file__).resolve().parents[2]
RUNTIMES = "system-map/runtimes.yaml"


def rules_of(violations):
    return [violation.rule for violation in violations]


def write_adr(tree, name, amendment):
    (tree / "docs/adr" / name).write_text(f"# Fixture decision\n\n**Status**: Accepted. {amendment}\n", encoding="utf-8")


def flow_tree(tmp_path, model=None):
    """A synthetic tree whose lists are single-line flow lists, as the repository's System Map writes them."""
    model = valid_model() if model is None else model
    tree = build_tree(tmp_path, model)
    for section, document in model.items():
        dumped = yaml.safe_dump(
            document, sort_keys=False, allow_unicode=True, default_flow_style=None, width=float("inf")
        )
        (tree / "system-map" / f"{section}.yaml").write_text(dumped, encoding="utf-8")
    return tree


def chain_tree(tmp_path):
    """ADR 0070 is amended by 0080, which is amended by 0090. modal-sandbox-runtime cites 0070 alone."""
    model = valid_model()
    find_entry(model, "modal-sandbox-runtime")["adrs"] = ["0070"]
    tree = flow_tree(tmp_path, model)
    write_adr(tree, "0070-chain-root.md", "**Amended by**: [ADR 0080](0080-chain-middle.md).")
    write_adr(tree, "0080-chain-middle.md", "**Amended by**: [ADR 0090](0090-chain-end.md).")
    write_adr(tree, "0090-chain-end.md", "")
    return tree


def adrs_of(tree, entry_id):
    """The adrs list that the tree's System Map holds for one entry."""
    for path in sorted((tree / "system-map").glob("*.yaml")):
        for entry in yaml.safe_load(path.read_text(encoding="utf-8"))["entries"]:
            if entry["id"] == entry_id:
                return entry["adrs"]
    raise KeyError(entry_id)


def test_chain_is_closed_by_appending_every_amender(tmp_path):
    """Citing 0070 alone breaks twice: 0080 is missing, and so is 0090, which amends 0080. One pass would stop at 0080."""
    tree = chain_tree(tmp_path)
    assert rules_of(check_system_map(tree)) == ["amended-by"]
    fix_amended_by(tree)
    assert adrs_of(tree, "modal-sandbox-runtime") == ["0070", "0080", "0090"]
    assert check_system_map(tree) == []


def test_second_run_changes_nothing(tmp_path):
    tree = chain_tree(tmp_path)
    fix_amended_by(tree)
    fixed = (tree / RUNTIMES).read_bytes()
    report = fix_amended_by(tree)
    assert report.additions == []
    assert (tree / RUNTIMES).read_bytes() == fixed


def test_repository_system_map_is_not_edited(tmp_path):
    """Write mode on a copy of the repository's map: a map that already cites every amender stays byte-identical."""
    shutil.copytree(ROOT / "system-map", tmp_path / "system-map")
    shutil.copytree(ROOT / "docs/adr", tmp_path / "docs/adr")
    before = {path.name: path.read_bytes() for path in (tmp_path / "system-map").iterdir()}
    report = fix_amended_by(tmp_path)
    assert (report.additions, report.unresolved, report.problems) == ([], [], [])
    assert {path.name: path.read_bytes() for path in (tmp_path / "system-map").iterdir()} == before


def test_amender_without_an_adr_file_is_reported_and_not_cited(tmp_path):
    """ADR 0070 is amended by 0099, which has no docs/adr file: it is reported, not cited. Existing citations keep their
    order, and 0030 still gets its amender 0040."""
    model = valid_model()
    find_entry(model, "modal-sandbox-runtime")["adrs"] = ["0030", "0070"]
    tree = flow_tree(tmp_path, model)
    write_adr(tree, "0070-amended-by-missing.md", "**Amended by**: [ADR 0099](0099-not-written.md).")
    report = fix_amended_by(tree)
    assert report.additions == [("system-map/runtimes.yaml", "modal-sandbox-runtime", ["0040"])]
    assert report.unresolved == [("system-map/runtimes.yaml", "modal-sandbox-runtime", "0070", "0099")]
    assert adrs_of(tree, "modal-sandbox-runtime") == ["0030", "0070", "0040"]
    assert rules_of(check_system_map(tree)) == ["amended-by"]


def test_block_style_list_is_reported_and_left_as_it_is(tmp_path):
    """The fixer edits single-line flow lists only. build_tree writes block lists, so this entry is reported instead."""
    model = valid_model()
    find_entry(model, "modal-sandbox-runtime")["adrs"] = ["0030"]
    tree = build_tree(tmp_path, model)
    before = (tree / RUNTIMES).read_bytes()
    report = fix_amended_by(tree)
    assert report.additions == []
    assert len(report.problems) == 1 and "modal-sandbox-runtime" in report.problems[0]
    assert (tree / RUNTIMES).read_bytes() == before


def test_missing_section_file_is_reported_not_passed_over(tmp_path):
    """A System Map file that does not exist is a problem for the run, not a silent pass; the other files are still fixed."""
    tree = chain_tree(tmp_path)
    (tree / "system-map/registries.yaml").unlink()
    report = fix_amended_by(tree)
    assert report.problems == ["system-map/registries.yaml does not exist, so it was not checked"]
    assert adrs_of(tree, "modal-sandbox-runtime") == ["0070", "0080", "0090"]


def test_command_lists_additions_then_writes_them(tmp_path, capsys):
    tree = chain_tree(tmp_path)
    assert main(["--check"], root=tree) == 1
    assert "would add 0080, 0090" in capsys.readouterr().out
    assert adrs_of(tree, "modal-sandbox-runtime") == ["0070"]
    assert main([], root=tree) == 0
    assert adrs_of(tree, "modal-sandbox-runtime") == ["0070", "0080", "0090"]
    assert main(["--check"], root=tree) == 0
