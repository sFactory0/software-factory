"""Baseline-aware Shared Agent Skills commits: repair invalid bundles one skill at a time."""

from __future__ import annotations

import pytest

from sandbox.config_store import CentralConfigStore
from sandbox.skills import (
    SkillsService,
    SkillsUnavailableError,
    SkillsValidationError,
    validate_skills_bundle,
)
from skills_store_support import MemoryGitHub

SKILL_ONE = "---\nname: one\ndescription: First skill.\n---\n\n# One\n"
SKILL_TWO = "---\nname: two\ndescription: Second skill.\n---\n\n# Two\n"
SKILL_THREE = "---\nname: three\ndescription: Third skill.\n---\n\n# Three\n"


def repository(files: dict[str, bytes]) -> MemoryGitHub:
    return MemoryGitHub(files=files)


def service(remote: MemoryGitHub) -> SkillsService:
    store = CentralConfigStore("owner", "token", request=remote)
    return SkillsService(store_factory=lambda: store)


def test_commit_repairs_a_bundle_with_multiple_invalid_skills_one_skill_at_a_time():
    remote = repository({
        "skills/one/SKILL.md": b"# No frontmatter\n",
        "skills/two/SKILL.md": b"---\nname: two\ndescription:\n---\n\n# Two\n",
    })
    skill_service = service(remote)
    snapshot = skill_service.read()
    initial = validate_skills_bundle(snapshot.files)
    assert "skills/one/SKILL.md: missing YAML frontmatter" in initial
    assert "skills/two/SKILL.md: frontmatter description is missing or empty" in initial
    with pytest.raises(SkillsUnavailableError):
        skill_service.load_for_launch()

    first = skill_service.commit(
        skill="one",
        message="Repair one",
        expected_head_sha=snapshot.head_sha,
        changes=[("skills/one/SKILL.md", SKILL_ONE)],
    )
    assert validate_skills_bundle(first.snapshot.files) == [
        "skills/two/SKILL.md: frontmatter description is missing or empty"
    ]

    second = skill_service.commit(
        skill="two",
        message="Repair two",
        expected_head_sha=first.snapshot.head_sha,
        changes=[("skills/two/SKILL.md", SKILL_TWO)],
    )
    assert validate_skills_bundle(second.snapshot.files) == []
    loaded = skill_service.load_for_launch()
    assert loaded.head_sha == second.snapshot.head_sha
    assert loaded.files["one/SKILL.md"] == SKILL_ONE.encode()
    assert loaded.files["two/SKILL.md"] == SKILL_TWO.encode()


def test_commit_allows_create_edit_and_delete_while_unrelated_invalid_skills_remain():
    broken_error = "skills/broken/SKILL.md: missing YAML frontmatter"
    remote = repository({
        "skills/broken/SKILL.md": b"# Broken\n",
        "skills/one/SKILL.md": SKILL_ONE.encode(),
    })
    skill_service = service(remote)
    head = skill_service.read().head_sha

    created = skill_service.commit(
        skill="three",
        message="Create three",
        expected_head_sha=head,
        changes=[("skills/three/SKILL.md", SKILL_THREE)],
    )
    assert validate_skills_bundle(created.snapshot.files) == [broken_error]
    deleted = skill_service.commit(
        skill="three",
        message="Delete three",
        expected_head_sha=created.snapshot.head_sha,
        changes=[("skills/three/SKILL.md", None)],
    )
    assert validate_skills_bundle(deleted.snapshot.files) == [broken_error]
    edited = skill_service.commit(
        skill="one",
        message="Edit one",
        expected_head_sha=deleted.snapshot.head_sha,
        changes=[("skills/one/SKILL.md", SKILL_ONE.replace("# One", "# One edited"))],
    )
    assert validate_skills_bundle(edited.snapshot.files) == [broken_error]
    fixed = skill_service.commit(
        skill="broken",
        message="Delete broken",
        expected_head_sha=edited.snapshot.head_sha,
        changes=[("skills/broken/SKILL.md", None)],
    )
    assert validate_skills_bundle(fixed.snapshot.files) == []
    assert set(remote.snapshot()) == {"skills/one/SKILL.md"}


def test_commit_rejects_new_errors_and_unfixed_changed_skills_when_baseline_is_invalid():
    partial = "---\nname: wrong\ndescription:\n---\n\n# One\n"
    remote = repository({
        "skills/one/SKILL.md": partial.encode(),
        "skills/two/SKILL.md": SKILL_TWO.encode(),
        "skills/two/notes.md": b"# Notes\n\n[One](../one/SKILL.md)\n",
    })
    skill_service = service(remote)
    head = skill_service.read().head_sha

    with pytest.raises(SkillsValidationError) as caught:
        skill_service.commit(
            skill="one",
            message="Only describe one",
            expected_head_sha=head,
            changes=[("skills/one/SKILL.md", partial.replace("description:", "description: Fixed."))],
        )
    assert any("frontmatter name must be one" in error for error in caught.value.errors)
    assert remote.refs["main"] == head

    with pytest.raises(SkillsValidationError) as caught:
        skill_service.commit(
            skill="two",
            message="Break two",
            expected_head_sha=head,
            changes=[("skills/two/SKILL.md", "# Broken two\n")],
        )
    assert any("skills/two/SKILL.md: missing YAML frontmatter" in error for error in caught.value.errors)
    assert remote.refs["main"] == head

    with pytest.raises(SkillsValidationError) as caught:
        skill_service.commit(
            skill="three",
            message="Add invalid three",
            expected_head_sha=head,
            changes=[("skills/three/SKILL.md", "# Broken three\n")],
        )
    assert any("skills/three/SKILL.md: missing YAML frontmatter" in error for error in caught.value.errors)
    assert remote.refs["main"] == head

    with pytest.raises(SkillsValidationError) as caught:
        skill_service.commit(
            skill="one",
            message="Delete linked one",
            expected_head_sha=head,
            changes=[("skills/one/SKILL.md", None)],
        )
    assert any(
        "skills/two/notes.md: broken relative link: ../one/SKILL.md" in error
        for error in caught.value.errors
    )
    assert remote.refs["main"] == head
