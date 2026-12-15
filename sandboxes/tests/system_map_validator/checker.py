"""Rules for the six System Map files: file set, entry shape, identifiers, paths, ADR and glossary references."""

from collections import Counter
from pathlib import Path, PurePosixPath
from typing import NamedTuple
import re

import yaml

from .coverage import coverage_problems
from .repository import Repository, path_problem, string_list

MAP_DIR = "system-map"
SECTION_KINDS = {
    "entry-points": (
        "subsystem", "cli", "http-api", "mcp", "worker", "sandbox-entrypoint",
        "cloudflare", "vercel-project", "ci-workflow", "compose-stack", "web-app",
    ),
    "ui": ("page-family", "component-family", "shell"),
    "auth": (
        "basic-auth", "scoped-credential", "bearer-token", "ssh-key", "oauth-flow",
        "provider-signin", "tailnet-device", "secret-injection",
    ),
    "storage": (
        "sqlite", "postgres", "object-storage", "modal-volume", "snapshot", "git-store",
        "host-file", "sandbox-file",
    ),
    "runtimes": (
        "modal-runtime", "openshell-backend", "docker-backend", "factory-host-service", "vercel-project",
        "cloudflare-pages", "vps-service", "container-image", "agent-provider", "local-service",
    ),
    "registries": ("factory-registry", "recorded-yaml", "data-file"),
}
REQUIRED_FIELDS = ("id", "name", "kind", "summary", "code", "docs", "adrs", "terms")
OPTIONAL_FIELDS = ("related", "commands")
SCALAR_FIELDS = ("id", "name", "kind", "summary")
TOP_LEVEL_FIELDS = ("section", "description", "entries")


class Violation(NamedTuple):
    """One broken rule. `rule` is the stable name tests assert on; `message` names the offending item."""

    rule: str
    message: str


def check_system_map(root: Path) -> list[Violation]:
    """Return every rule the System Map under `root` breaks. An empty list means the map passes."""
    violations = _check_file_set(root)
    items = []
    for section in SECTION_KINDS:
        found, entries = _load_section(root, section)
        violations.extend(found)
        items.extend((section, entry) for entry in entries)
    violations.extend(_check_identifiers(items))
    repository = Repository(root)
    for section, entry in items:
        violations.extend(_check_entry(section, entry, repository))
    violations.extend(Violation(rule, message) for rule, message in coverage_problems(root, items))
    return violations


def _check_file_set(root):
    folder = root / MAP_DIR
    expected = {f"{section}.yaml" for section in SECTION_KINDS}
    violations = [
        Violation("file-missing", f"{MAP_DIR}/{name} does not exist")
        for name in sorted(expected)
        if not (folder / name).is_file()
    ]
    for path in sorted(folder.glob("*")):
        if path.suffix in (".yaml", ".yml") and path.is_file() and path.name not in expected:
            violations.append(
                Violation("file-unexpected", f"{MAP_DIR}/{path.name} is not one of the six System Map files")
            )
    return violations


def _load_section(root, section):
    name = f"{MAP_DIR}/{section}.yaml"
    path = root / name
    if not path.is_file():
        return [], []  # Reported once by file-missing.
    try:
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as error:
        return [Violation("file-parse", f"{name} is not readable YAML: {error}")], []
    if not isinstance(document, dict):
        return [Violation("file-parse", f"{name} must be a mapping with section and entries")], []
    violations = [
        Violation("file-unknown-field", f"{name} has unknown top-level field {field!r}")
        for field in sorted(set(document) - set(TOP_LEVEL_FIELDS), key=str)
    ]
    if document.get("section") != section:
        violations.append(
            Violation("section", f"{name} declares section {document.get('section')!r}; expected {section!r}")
        )
    entries = document.get("entries")
    if not isinstance(entries, list) or not entries:
        violations.append(Violation("entries", f"{name} must list at least one entry under entries"))
        return violations, []
    valid = []
    for number, entry in enumerate(entries, start=1):
        if isinstance(entry, dict):
            valid.append(entry)
        else:
            violations.append(Violation("entry-shape", f"{name} entry {number} is not a mapping"))
    return violations, valid


def _label(section, entry):
    return f"{MAP_DIR}/{section}.yaml entry {entry.get('id')!r}"


def _check_identifiers(items):
    ids = [entry["id"] for _section, entry in items if isinstance(entry.get("id"), str)]
    violations = [
        Violation("id-duplicate", f"id {identifier!r} is declared by more than one entry")
        for identifier, count in sorted(Counter(ids).items())
        if count > 1
    ]
    known = set(ids)
    for section, entry in items:
        for related in string_list(entry.get("related")):
            if related not in known:
                violations.append(
                    Violation("related", f"{_label(section, entry)} relates to unknown id {related!r}")
                )
    return violations


def _check_entry(section, entry, repository):
    label = _label(section, entry)
    violations = _check_fields(label, entry)
    violations.extend(_check_kind(label, section, entry))
    for value in string_list(entry.get("code")):
        problem = path_problem(value)
        if problem:
            violations.append(Violation(problem[0], f"{label} code {value!r} {problem[1]}"))
        elif not (repository.root / value).exists():
            violations.append(Violation("path-missing", f"{label} code {value!r} does not exist"))
    for value in string_list(entry.get("docs")):
        problem = path_problem(value)
        if problem:
            violations.append(Violation(problem[0], f"{label} doc {value!r} {problem[1]}"))
        elif PurePosixPath(value).suffix != ".md":
            violations.append(Violation("docs-suffix", f"{label} doc {value!r} must be a Markdown .md file"))
        elif not (repository.root / value).is_file():
            violations.append(Violation("path-missing", f"{label} doc {value!r} does not exist"))
    cited = set()
    adrs = entry.get("adrs")
    for value in (adrs if isinstance(adrs, list) else []):
        if not (isinstance(value, str) and re.fullmatch(r"[0-9]{4}", value)):
            violations.append(
                Violation("adr-format", f"{label} cites ADR {value!r}; write a quoted four-digit string such as '0027'")
            )
        elif repository.adr_files(value):
            cited.add(value)
        else:
            violations.append(Violation("adr-missing", f"{label} cites ADR {value}, but docs/adr has no {value}-*.md"))
    for term in string_list(entry.get("terms")):
        if term not in repository.terms:
            violations.append(
                Violation("term", f"{label} term {term!r} is not a **Term** heading in GLOSSARY.md or resource-plane/GLOSSARY.md")
            )
    cited_terms = {term.casefold() for term in string_list(entry.get("terms"))}
    for field in ("name", "summary"):
        text = entry.get(field)
        if isinstance(text, str):
            scanned = repository.without_terms(text)
            violations.extend(
                Violation("avoided-term", f"{label} {field} uses retired synonym {phrase!r}")
                for phrase, pattern, owners in repository.retired
                if (owners is None or owners & cited_terms) and pattern.search(scanned)
            )
    for number in sorted(cited):
        for amender in sorted(repository.amenders(number) - cited):
            violations.append(
                Violation("amended-by", f"{label} cites ADR {number}, which is amended by ADR {amender}; cite ADR {amender} too")
            )
    return violations


def _check_fields(label, entry):
    known = set(REQUIRED_FIELDS + OPTIONAL_FIELDS)
    violations = [
        Violation("field-missing", f"{label} has no {field!r} field")
        for field in REQUIRED_FIELDS
        if field not in entry
    ]
    violations.extend(
        Violation("field-unknown", f"{label} has unknown field {field!r}")
        for field in sorted(set(entry) - known, key=str)
    )
    for field in sorted(known.intersection(entry)):
        if field in SCALAR_FIELDS:
            violations.extend(_check_scalar(label, field, entry[field]))
        else:
            violations.extend(_check_list(label, field, entry[field]))
    return violations


def _check_scalar(label, field, value):
    if not isinstance(value, str):
        return [Violation("field-type", f"{label} field {field!r} must be a string")]
    if not value.strip():
        return [Violation("field-empty", f"{label} field {field!r} is empty")]
    return []


def _check_list(label, field, value):
    if not isinstance(value, list):
        return [Violation("field-type", f"{label} field {field!r} must be a list")]
    if not value:
        return [Violation("field-empty", f"{label} field {field!r} is empty")]
    if field == "adrs":  # Each ADR value is checked on its own, so the message can explain the quoting.
        return []
    if not all(isinstance(item, str) for item in value):
        return [Violation("field-type", f"{label} field {field!r} must be a list of strings")]
    if any(not item.strip() for item in value):
        return [Violation("field-empty", f"{label} field {field!r} holds a blank item")]
    return []


def _check_kind(label, section, entry):
    kind = entry.get("kind")
    violations = []
    if "kind" in entry and kind not in SECTION_KINDS[section]:
        violations.append(Violation("kind", f"{label} kind {kind!r} is not an allowed kind for {section}.yaml"))
    if "commands" in entry and kind != "cli":
        violations.append(Violation("commands", f"{label} lists commands, which only cli entries may list"))
    return violations
