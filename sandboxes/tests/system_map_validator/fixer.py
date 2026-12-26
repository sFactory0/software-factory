"""On-demand fixer for the amended-by rule: appends the ADRs that amend each entry's citations.

checker.py requires an entry that cites an ADR to cite every ADR that amends it, and each of those to cite its own
amenders, so one amendment fans out through a closure. This fixer walks that closure with Repository.amenders, the lookup
the checker uses, and appends the missing quoted IDs to each single-line adrs list. It only appends: a citation is never
removed or reordered, and an amender without a docs/adr file is reported, not cited. It is run by hand and is not a
Developer Check (ADR 0187).
"""

from pathlib import Path
from typing import NamedTuple
import argparse
import re
import sys

import yaml

from .checker import MAP_DIR, SECTION_KINDS
from .repository import Repository

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
ADR_NUMBER = re.compile(r"[0-9]{4}")  # The same rule as the checker's adr-format check.


class FixReport(NamedTuple):
    """What one run found. additions: (file, entry id, appended ADR numbers). unresolved: (file, entry id, cited ADR,
    amender with no docs/adr file). problems: files or lists this fixer leaves for a person to edit."""

    additions: list
    unresolved: list
    problems: list


def closure_additions(repository, cited):
    """Return (added, unresolved) for the cited ADR numbers. added is the closure under amendment in discovery order;
    unresolved holds (cited ADR, amender) pairs whose amender has no docs/adr file."""
    order = list(dict.fromkeys(cited))
    known = set(order)
    added, unresolved = [], []
    index = 0
    while index < len(order):
        number = order[index]
        index += 1
        for amender in sorted(repository.amenders(number)):
            if amender in known:
                continue
            known.add(amender)
            if repository.adr_files(amender):
                order.append(amender)
                added.append(amender)
            else:
                unresolved.append((number, amender))
    return added, unresolved


def _value(mapping, key):
    """The value node stored under `key` in a mapping node, or None."""
    if not isinstance(mapping, yaml.MappingNode):
        return None
    for key_node, value_node in mapping.value:
        if isinstance(key_node, yaml.ScalarNode) and key_node.value == key:
            return value_node
    return None


def _adrs_lists(document_node):
    """(entry index, entry id, adrs node) for each entry whose adrs value is a sequence, in file order."""
    entries = _value(document_node, "entries")
    if not isinstance(entries, yaml.SequenceNode):
        return []
    found = []
    for index, entry in enumerate(entries.value):
        adrs = _value(entry, "adrs")
        identifier = _value(entry, "id")
        if isinstance(adrs, yaml.SequenceNode):
            found.append((index, identifier.value if isinstance(identifier, yaml.ScalarNode) else None, adrs))
    return found


def _fix_file(name, text, repository):
    """Return (new text, additions, unresolved, problems) for one System Map file. Only the adrs lists may change: the
    new text must parse to the original document with the appended IDs, or the file is refused."""
    expected = yaml.safe_load(text)
    additions, unresolved, problems, insertions = [], [], [], []
    for index, identifier, node in _adrs_lists(yaml.compose(text, Loader=yaml.SafeLoader)):
        values = expected["entries"][index]["adrs"]
        cited = [value for value in values if isinstance(value, str) and ADR_NUMBER.fullmatch(value)]
        added, missing = closure_additions(repository, cited)
        unresolved.extend((name, identifier, number, amender) for number, amender in missing)
        if not added:
            continue
        if not node.flow_style or node.start_mark.line != node.end_mark.line:
            problems.append(f"{name} entry {identifier!r}: adrs is not a single-line list; add {', '.join(added)} by hand")
            continue
        separator = ", " if values else ""
        insertions.append((node.end_mark.index - 1, separator + ", ".join(f'"{number}"' for number in added)))
        expected["entries"][index]["adrs"] = values + added
        additions.append((name, identifier, added))
    new_text = text
    for position, inserted in sorted(insertions, reverse=True):
        new_text = new_text[:position] + inserted + new_text[position:]
    if new_text != text and yaml.safe_load(new_text) != expected:
        raise ValueError("the edit would change more than the adrs lists")
    return new_text, additions, unresolved, problems


def fix_amended_by(root, write=True):
    """Find the amenders each System Map entry under `root` lacks and, when `write` is true, append them. A file is
    rewritten only when its text changes. Returns a FixReport."""
    repository = Repository(root)
    report = FixReport(additions=[], unresolved=[], problems=[])
    for section in SECTION_KINDS:
        name = f"{MAP_DIR}/{section}.yaml"
        path = root / name
        if not path.is_file():
            report.problems.append(f"{name} does not exist, so it was not checked")
            continue
        try:
            text = path.read_bytes().decode("utf-8")
            new_text, additions, unresolved, problems = _fix_file(name, text, repository)
        except (OSError, ValueError, yaml.YAMLError) as error:
            report.problems.append(f"{name} was left unchanged: {error}")
            continue
        report.additions.extend(additions)
        report.unresolved.extend(unresolved)
        report.problems.extend(problems)
        if write and new_text != text:
            path.write_bytes(new_text.encode("utf-8"))
    return report


def main(argv=None, root=REPOSITORY_ROOT):
    """Command line: append the missing amenders, or with --check only list them. Exits 1 when additions are pending
    under --check, or when an amender cannot be cited."""
    parser = argparse.ArgumentParser(description="Append the ADRs that amend each System Map entry's cited ADRs.")
    parser.add_argument("--check", action="store_true", help="list the additions without writing them")
    args = parser.parse_args(argv)
    report = fix_amended_by(root, write=not args.check)
    verb = "would add" if args.check else "added"
    for name, identifier, added in report.additions:
        print(f"{name} entry {identifier!r}: {verb} {', '.join(added)}")
    for name, identifier, cited, amender in report.unresolved:
        print(
            f"{name} entry {identifier!r}: cites ADR {cited}, which is amended by ADR {amender}; "
            f"docs/adr has no {amender}-*.md, so ADR {amender} is not cited"
        )
    for problem in report.problems:
        print(problem)
    if not (report.additions or report.unresolved or report.problems):
        print("System Map: every entry cites the ADRs that amend its citations.")
    pending = args.check and bool(report.additions)
    return 1 if pending or report.unresolved or report.problems else 0


if __name__ == "__main__":
    sys.exit(main())
