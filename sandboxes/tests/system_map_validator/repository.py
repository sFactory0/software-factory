"""Repository lookups the System Map checks against: path shape, glossary terms, retired synonyms and ADR files."""

from pathlib import Path, PurePosixPath
import os
import re

GLOSSARIES = ("GLOSSARY.md", "resource-plane/GLOSSARY.md")
EXCLUDED_DIRS = frozenset({".git", "node_modules", ".next", ".venv", "__pycache__"})
# Next.js route segments such as [id] are literal folder names; only these two make a path a glob.
GLOB_CHARACTERS = frozenset("*?")
TERM_HEADING = re.compile(r"^\*\*([^*\n]+)\*\*:", re.MULTILINE)
AVOID_LINE = re.compile(r"^_Avoid_:[ \t]*(.+)$", re.MULTILINE)
AMENDED_BY = re.compile(r"amended by", re.IGNORECASE)
ADR_MENTION = re.compile(r"\bADRs?\s+([0-9]{4})\b")


def string_list(value):
    """Return `value` when it is a list of non-blank strings, else an empty list. Shape errors belong to the field rules."""
    if isinstance(value, list) and all(isinstance(item, str) and item.strip() for item in value):
        return value
    return []


def path_problem(value):
    """Return (rule, detail) when `value` is not an exact path inside the repository, else None."""
    if GLOB_CHARACTERS.intersection(value):
        return "path-glob", "is a glob; list exact paths"
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts or not path.parts:
        return "path-outside", "must name a path inside the repository"
    return None


def walk(root):
    """Yield (directory, subdirectory names, file names) under `root`, skipping dependency, cache and venv trees."""
    for directory, subdirectories, files in os.walk(root):
        subdirectories[:] = sorted(name for name in subdirectories if name not in EXCLUDED_DIRS)
        yield Path(directory), subdirectories, files


def _split_outside_parentheses(text):
    """Split a `_Avoid_:` list on commas that are not inside a parenthetical gloss."""
    pieces, depth, current = [], 0, []
    for char in text:
        if char == "(":
            depth += 1
        elif char == ")":
            depth = max(depth - 1, 0)
        if char == "," and depth == 0:
            pieces.append("".join(current))
            current = []
        else:
            current.append(char)
    pieces.append("".join(current))
    return [piece.strip() for piece in pieces if piece.strip()]


def _phrase_pattern(phrase):
    """Match the phrase as whole words, ignoring case and any run of whitespace between its words."""
    words = r"\s+".join(re.escape(word) for word in phrase.split())
    return re.compile(rf"(?<!\w){words}(?!\w)", re.IGNORECASE)


class Repository:
    """Glossary, retired-synonym and ADR lookups for one repository root. ADR amendment reads are cached."""

    def __init__(self, root):
        self.root = root
        texts = [(root / name).read_text(encoding="utf-8") for name in GLOSSARIES if (root / name).is_file()]
        self.terms = {term.strip() for text in texts for term in TERM_HEADING.findall(text)}
        headings = {term.casefold() for term in self.terms}
        scoped = {}  # casefold phrase -> [display phrase, owning terms, retired everywhere?]
        for text in texts:
            owner = None
            for line in text.splitlines():
                heading = TERM_HEADING.match(line)
                if heading:
                    owner = heading.group(1).strip()
                    continue
                avoid = AVOID_LINE.match(line)
                if not avoid:
                    continue
                for piece in _split_outside_parentheses(avoid.group(1)):
                    phrase = re.sub(r"\s*\([^()]*\)$", "", piece).strip()
                    if not phrase or phrase.casefold() in headings:
                        continue
                    record = scoped.setdefault(phrase.casefold(), [phrase, set(), False])
                    if owner is None or len(phrase.split()) > 1:
                        record[2] = True
                    else:
                        record[1].add(owner.casefold())
        # A multi-word synonym is retired everywhere. A single word is retired only in entries that cite its owning term.
        self.retired = [
            (phrase, _phrase_pattern(phrase), None if everywhere else frozenset(owners))
            for phrase, owners, everywhere in scoped.values()
        ]
        self._term_patterns = [_phrase_pattern(term) for term in sorted(self.terms, key=len, reverse=True)]
        self._amenders = {}

    def without_terms(self, text):
        """The text with glossary term names removed, so 'T3 Code Server' is not read as the retired word 'server'."""
        for pattern in self._term_patterns:
            text = pattern.sub(" ", text)
        return text

    def adr_files(self, number):
        """The ADR files for a four-digit number, as docs/adr/<N>-*.md."""
        return sorted((self.root / "docs/adr").glob(f"{number}-*.md"))

    def amenders(self, number):
        """ADR numbers named after 'Amended by' on any line of the ADR's text; case does not matter."""
        if number not in self._amenders:
            found = set()
            for path in self.adr_files(number):
                for line in path.read_text(encoding="utf-8").splitlines():
                    for match in AMENDED_BY.finditer(line):
                        found.update(ADR_MENTION.findall(line[match.end():]))
            self._amenders[number] = found
        return self._amenders[number]
