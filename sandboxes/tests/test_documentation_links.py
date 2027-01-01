"""Keep current documentation links resolvable and rendered docs links inside docs/."""

from pathlib import Path
import posixpath
import re
from urllib.parse import unquote, urlsplit


ROOT = Path(__file__).resolve().parents[2]
INLINE_LINK = re.compile(r"(!?)\[[^\]\n]*\]\(([^\s)]+)")


def escaping_docs_markdown_links(repo_root: Path) -> list[tuple[str, str, str]]:
    """Return relative Markdown links from docs/** whose lexical target leaves docs/.

    Zensical builds docs/ as the site root: a link such as ../../GLOSSARY.md
    resolves on disk but has no site page, so --strict aborts. Links through
    docs/reference/<name>.md stay lexically inside docs/ and render the
    symlinked root document. Anchors, external URLs, images and non-Markdown
    targets such as repository source files are not page links.
    """
    docs_root = repo_root / "docs"
    escaping = []
    for source in sorted(docs_root.rglob("*.md")):
        if source.is_symlink():
            continue
        relative_source = source.relative_to(repo_root).as_posix()
        for match in INLINE_LINK.finditer(source.read_text()):
            if match.group(1) == "!":
                continue
            target = match.group(2)
            parsed = urlsplit(target)
            if parsed.scheme or parsed.netloc or not parsed.path or parsed.path.startswith("/"):
                continue
            path = unquote(parsed.path)
            if not path.lower().endswith(".md"):
                continue
            destination = posixpath.normpath(posixpath.join(posixpath.dirname(relative_source), path))
            if not destination.startswith("docs/"):
                escaping.append((relative_source, target, destination))
    return escaping


def test_current_documentation_local_links_resolve():
    # Historical ADRs retain their original context and paths. Symlinked site
    # pages are checked through their canonical root documents instead.
    sources = [
        ROOT / name
        for name in (
            "AGENTS.md", "readme.md", "CONTRIBUTING.md", "SECURITY.md", "GLOSSARY.md",
            "app-template/README.md", "dashboard/README.md", "resource-plane/README.md", "resource-plane/GLOSSARY.md",
        )
    ]
    sources.extend(
        path for path in (ROOT / "docs").rglob("*.md")
        if "adr" not in path.relative_to(ROOT / "docs").parts and not path.is_symlink()
    )
    broken = []
    for source in sources:
        for target in re.findall(r"\]\(([^\s)]+)", source.read_text()):
            parsed = urlsplit(target)
            if parsed.scheme == "file":
                broken.append(f"{source.relative_to(ROOT)}: machine-local URL {target}")
            elif not parsed.scheme and parsed.path:
                destination = source.parent / unquote(parsed.path)
                if not destination.exists():
                    broken.append(f"{source.relative_to(ROOT)}: {target}")
    assert not broken, "Unresolved documentation links:\n" + "\n".join(broken)


def test_documentation_markdown_links_stay_inside_the_docs_tree():
    escaping = escaping_docs_markdown_links(ROOT)
    assert not escaping, (
        "Markdown links in docs/ must stay inside docs/; link root rendered policy documents through "
        "docs/reference/<name>.md:\n"
        + "\n".join(f"{source}: {target} -> {destination}" for source, target, destination in escaping)
    )


def test_escaping_docs_link_guard_rejects_pre_fix_link_and_allows_valid_links(tmp_path):
    docs = tmp_path / "docs"
    (docs / "agents").mkdir(parents=True)
    (docs / "reference").mkdir(parents=True)
    (tmp_path / "GLOSSARY.md").write_text("# Glossary\n[would escape if the symlink were scanned](../../outside.md)\n")
    (docs / "reference" / "glossary.md").symlink_to("../../GLOSSARY.md")
    (tmp_path / "sandbox").mkdir()
    (tmp_path / "sandbox" / "costs.py").write_text("VALUE = 1\n")
    (docs / "agents" / "pending-work.md").write_text(
        "\n".join(
            [
                "[GLOSSARY.md](../../GLOSSARY.md)",
                "[GLOSSARY.md](../reference/glossary.md#terms)",
                "[Testing policy](../reference/testing.md#verify-and-report)",
                "[External](https://example.com/GLOSSARY.md)",
                "[Anchor](#section)",
                "![Glossary diagram](../../GLOSSARY.md)",
                "[Source](../../sandbox/costs.py)",
            ]
        )
        + "\n"
    )
    assert escaping_docs_markdown_links(tmp_path) == [
        ("docs/agents/pending-work.md", "../../GLOSSARY.md", "GLOSSARY.md")
    ]
