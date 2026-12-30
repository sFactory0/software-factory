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

def test_unattached_provider_docs_are_scoped_to_exclusive_codex_and_claude():
    adr_0214 = _text("docs/adr/0214-sign-ins-are-held-on-the-factory-host-and-leased.md")
    for phrase in (
        "For the Exclusive Providers (Codex and Claude)",
        "primary and extra-account instances",
        "Shared Providers (Antigravity and OpenCode) are unchanged",
        "starts that Provider for manual sign-in as before",
    ):
        assert phrase in adr_0214, f"ADR 0214 Decision 6 lost exclusive scope or shared behavior: {phrase}"

    adr_0206 = _text("docs/adr/0206-openshell-sandboxes-attach-provider-credentials-through-a-provider-plan.md")
    for phrase in (
        "When no Host Sign-in is leased",
        "the Provider is absent from the model menu and favorites",
        "Selected Accounts still stops the launch with HTTP 409",
        "separate payload element",
    ):
        assert phrase in adr_0206, f"ADR 0206 Decision 4 or snapshot refresh wording missing: {phrase}"

    adr_0210 = _text("docs/adr/0210-docker-cloud-sandboxes-are-a-third-sandbox-backend.md")
    for phrase in (
        "unattached Codex or Claude Provider is disabled in T3 Code",
        "Shared Providers (Antigravity and OpenCode) keep manual sign-in as before",
    ):
        assert phrase in adr_0210, f"ADR 0210 Decision 5 lost the amended fallback wording: {phrase}"

    glossary = _text("GLOSSARY.md")
    for phrase in (
        "For a Shared Sign-in Provider (Antigravity and OpenCode) the sandbox starts that Provider for manual sign-in",
        "For an Exclusive Sign-in Provider (Codex and Claude) explicit `none` yields no lease and the Provider is disabled in T3 Code",
        "An unattached Codex or Claude Provider has no Provider Attachment",
    ):
        assert phrase in glossary, f"GLOSSARY.md lost the shared/exclusive unattached wording: {phrase}"

    dashboard = _text("dashboard/README.md")
    assert "an unattached Codex or Claude Provider is disabled in T3 Code" in dashboard
