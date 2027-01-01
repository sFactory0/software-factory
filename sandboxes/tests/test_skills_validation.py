"""Shared Agent Skill validation parity and public-default checks (ADR 0243, ADR 0253)."""

from __future__ import annotations

import pytest

from sandbox.skills import load_public_defaults, validate_skills_bundle


def skill(name: str, body: str = "Body.\n", extra: str = "") -> bytes:
    return f"---\nname: {name}\ndescription: {name} skill.\n{extra}---\n\n{body}".encode("utf-8")


def test_public_shared_skills_pass_validation():
    files = load_public_defaults()
    assert files
    assert validate_skills_bundle(files) == []


def test_frontmatter_missing_skill_and_name_mismatch_are_named():
    files = {
        "broken/SKILL.md": b"---\nname: wrong\ndescription:\ndisable-model-invocation: maybe\n---\n\n[missing](nope.md) [escape](../../../../x.md)\n",
        "no-frontmatter/SKILL.md": b"# No frontmatter\n",
        "no-skill/guide.md": b"# No SKILL.md\n",
    }
    errors = validate_skills_bundle(files)
    assert any("frontmatter name must be broken" in error for error in errors)
    assert any("description is missing or empty" in error for error in errors)
    assert any("disable-model-invocation must be true or false" in error for error in errors)
    assert any("broken relative link: nope.md" in error for error in errors)
    assert any("link escapes the skills/ bundle: ../../../../x.md" in error for error in errors)
    assert any("missing YAML frontmatter" in error for error in errors)
    assert any("missing SKILL.md for skill directory no-skill" in error for error in errors)


def test_codex_and_claude_user_only_flags_must_agree():
    files = {
        "claude-only/SKILL.md": skill("claude-only", extra="disable-model-invocation: true\n"),
        "codex-only/SKILL.md": skill("codex-only"),
        "codex-only/agents/openai.yaml": b"policy:\n  allow_implicit_invocation: false\n",
        "misplaced/SKILL.md": skill("misplaced"),
        "misplaced/agents/openai.yaml": b"interface:\n  allow_implicit_invocation: false\n",
        "both/SKILL.md": skill("both", extra="disable-model-invocation: true\n"),
        "both/agents/openai.yaml": b"policy:\n  allow_implicit_invocation: false\n",
    }
    errors = validate_skills_bundle(files)
    assert any("disable-model-invocation: true needs policy.allow_implicit_invocation: false" in error for error in errors)
    assert any("agents/openai.yaml forbids implicit invocation" in error for error in errors)
    assert any("declare allow_implicit_invocation as true or false" in error for error in errors)
    assert not any("skills/both/" in error for error in errors)


def test_cross_skill_links_resolve_inside_the_bundle_and_fenced_links_are_ignored():
    files = {
        "a/SKILL.md": skill("a", "[b](../b/SKILL.md#part)\n"),
        "b/SKILL.md": skill("b", "```markdown\n[template](not-real.md)\n```\n\n[guide](guide.md)\n"),
        "b/guide.md": b"# Guide\n",
        "b/references/api.md": b"[external](/docs/sdk)\n",
    }
    assert validate_skills_bundle(files) == []


def test_crlf_fenced_code_blocks_are_ignored():
    files = {
        "a/SKILL.md": (
            "---\r\nname: a\r\ndescription: a skill.\r\n---\r\n\r\n"
            "```markdown\r\n[template](not-real.md)\r\nInvoke `ship`.\r\n```\r\n\r\n"
            "[guide](guide.md)\r\n"
        ).encode("utf-8"),
        "a/guide.md": b"# Guide\r\n",
        "ship/SKILL.md": skill("ship", extra="disable-model-invocation: true\n"),
        "ship/agents/openai.yaml": b"policy:\n  allow_implicit_invocation: false\n",
    }
    assert validate_skills_bundle(files) == []


def test_root_directory_links_resolve_to_the_bundle_root():
    files = {
        "a/SKILL.md": skill("a", "[root](../)\n[named root](..)\n"),
        "a/docs/guide.md": b"[root](../../)\n",
    }
    assert validate_skills_bundle(files) == []


@pytest.mark.parametrize("target", ["%FF", "caf%C3%A9%FF.md", "%C0%AF"])
def test_malformed_percent_encoded_utf8_link_targets_are_rejected(target: str):
    files = {"a/SKILL.md": skill("a", f"[bad]({target})\n")}
    errors = validate_skills_bundle(files)
    assert errors == [f"skills/a/SKILL.md: invalid link target {target}"]


def test_valid_percent_encoded_utf8_relative_links_resolve():
    files = {
        "a/SKILL.md": skill("a", "[cafe](caf%C3%A9.md)\n"),
        "a/café.md": b"# Cafe\n",
    }
    assert validate_skills_bundle(files) == []


@pytest.mark.parametrize(
    "body",
    [
        "Invoke `ship` with the branch.\n",
        "Then use the `ship` skill.\n",
        "Run $ship when the checks pass.\n",
        "Call [`ship`](../ship/SKILL.md) after review.\n",
        "Call the Skill tool once, for \"ship\".\n",
    ],
)
def test_invoking_a_user_only_skill_is_rejected(body: str):
    files = {
        "ship/SKILL.md": skill("ship", extra="disable-model-invocation: true\n"),
        "ship/agents/openai.yaml": b"policy:\n  allow_implicit_invocation: false\n",
        "plan/SKILL.md": skill("plan", body),
    }
    errors = validate_skills_bundle(files)
    assert len(errors) == 1
    assert "tells the agent to invoke the user-only skill ship" in errors[0]
    assert errors[0].startswith("skills/plan/SKILL.md:")


def test_reading_a_user_only_skill_and_operator_wording_pass():
    files = {
        "ship/SKILL.md": skill("ship", extra="disable-model-invocation: true\n"),
        "ship/agents/openai.yaml": b"policy:\n  allow_implicit_invocation: false\n",
        "plan/SKILL.md": skill(
            "plan",
            "Read and follow [`ship`](../ship/SKILL.md).\n"
            "The operator runs `ship`; the `ship` skill merges.\n"
            "Never invoke `ship` on your own.\n",
        ),
    }
    assert validate_skills_bundle(files) == []


def test_bundle_validation_requires_at_least_one_skill_and_valid_paths():
    errors = validate_skills_bundle({"contract.json": b"{}"})
    assert errors == ["skills/: no skill directories were found"]
    errors = validate_skills_bundle({"../escape/SKILL.md": skill("escape")})
    assert any("invalid path" in error for error in errors)
