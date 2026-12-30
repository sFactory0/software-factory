"""ADR 0214 and the guides describe the Shared/Exclusive launch selection rules and explicit none."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _text(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def test_adr_0214_amends_the_launch_selection_forms_and_explicit_none():
    adr = _text("docs/adr/0214-sign-ins-are-held-on-the-factory-host-and-leased.md")
    for phrase in (
        "## Amendment 2026-12-30: launch selection forms and explicit none",
        "Sharing mode decides the launch form controls",
        "Exclusive Providers (Codex and Claude)",
        "Shared Providers (Antigravity and OpenCode)",
        "Zero checked accounts, or a hidden empty Shared Provider, sends explicit `\"none\"`",
        "records the reason `not_selected`",
        "logs `none (not_selected)`",
        "test_sign_ins_launch.py",
    ):
        assert phrase in adr, f"ADR 0214 lost launch selection wording: {phrase}"


def test_glossary_defines_explicit_none_and_the_sharing_split():
    glossary = _text("GLOSSARY.md")
    for phrase in (
        "**No Sign-in Selection**:",
        "The explicit launch selection `none` for one Provider.",
        "records the reason `not_selected`",
        "prints `none (not_selected)`",
        "Shared Sign-in Providers (Antigravity and OpenCode) show account checkboxes directly",
        "Exclusive Sign-in Providers (Codex and Claude) keep Automatic and Select accounts",
    ):
        assert phrase in glossary, f"GLOSSARY.md lost launch selection wording: {phrase}"


def test_guides_and_readme_describe_shared_defaults_and_none():
    for relative in (
        "dashboard/README.md",
        "docs/guides/control-plane.md",
        "docs/guides/ai-tooling.md",
        "readme.md",
    ):
        text = _text(relative)
        assert "not_selected" in text, f"{relative} does not record the not_selected reason"
        assert "Shared" in text and "Exclusive" in text, f"{relative} does not describe the sharing split"
        assert "none" in text, f"{relative} does not name the explicit none selection"
