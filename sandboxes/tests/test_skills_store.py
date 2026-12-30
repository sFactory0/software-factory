"""Central Config Store atomic skill commits, seeding once, validation and fail-closed reads."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from sandbox.config_store import (
    CentralConfigStore,
    ConfigStoreStaleError,
)
from sandbox.skills import (
    SKILLS_PREFIX,
    SkillsService,
    SkillsStaleError,
    SkillsUnavailableError,
    SkillsUnconfiguredError,
    SkillsValidationError,
    snapshot_view,
    validate_skills_bundle,
)
from skills_store_support import MemoryGitHub

SKILL_ONE = "---\nname: one\ndescription: First skill.\n---\n\n# One\n"
SKILL_TWO = "---\nname: two\ndescription: Second skill.\n---\n\n# Two\n"


def defaults() -> dict[str, bytes]:
    return {
        "one/SKILL.md": SKILL_ONE.encode(),
        "two/SKILL.md": SKILL_TWO.encode(),
        "contract.json": b'{"skills":["one","two"]}\n',
    }


def repository(files: dict[str, bytes] | None = None) -> MemoryGitHub:
    return MemoryGitHub(files=files or {})


def service(remote: MemoryGitHub, seed: dict[str, bytes] | None = None) -> SkillsService:
    store = CentralConfigStore("owner", "token", request=remote)
    return SkillsService(store_factory=lambda: store, defaults_loader=lambda: dict(seed or defaults()))


def test_commit_files_lands_every_change_in_one_commit_and_deletes_atomically():
    remote = repository()
    store = CentralConfigStore("owner", "token", request=remote)
    branch, head, _tree = store.head()
    assert (branch, head) == ("main", "commit-1")
    result = store.commit_files(
        [
            ("skills/one/SKILL.md", SKILL_ONE.encode()),
            ("skills/one/guide.md", b"# Guide\n"),
        ],
        "add one",
        expected_head_sha=head,
    )
    assert result.branch == "main"
    assert result.changed == ("skills/one/SKILL.md", "skills/one/guide.md")
    assert remote.snapshot() == {
        "skills/one/SKILL.md": SKILL_ONE.encode(),
        "skills/one/guide.md": b"# Guide\n",
    }
    commits = [call for call in remote.calls if call[0] == "POST" and call[1].endswith("/git/commits")]
    assert len(commits) == 1
    assert commits[0][2]["parents"] == ["commit-1"]
    assert commits[0][2]["message"] == "add one"
    patched = [call for call in remote.calls if call[0] == "PATCH"][-1]
    assert patched[2] == {"sha": result.commit_sha, "force": False}

    deleted = store.commit_files(
        [("skills/one/guide.md", None)],
        "remove guide",
        expected_head_sha=result.commit_sha,
    )
    assert deleted.changed == ("skills/one/guide.md",)
    assert remote.snapshot() == {"skills/one/SKILL.md": SKILL_ONE.encode()}
    assert len([call for call in remote.calls if call[0] == "POST" and call[1].endswith("/git/commits")]) == 2


def test_commit_files_refuses_a_stale_expected_head_before_writing_blobs():
    remote = repository()
    store = CentralConfigStore("owner", "token", request=remote)
    before = len(remote.calls)
    with pytest.raises(ConfigStoreStaleError):
        store.commit_files(
            [("skills/one/SKILL.md", SKILL_ONE.encode())],
            "stale",
            expected_head_sha="commit-old",
        )
    assert len(remote.calls) == before + 3  # metadata, ref, commit
    assert not [call for call in remote.calls if call[1].endswith("/git/blobs")]


def test_commit_files_maps_a_non_fast_forward_ref_update_to_stale_without_mutating_the_ref():
    remote = repository()
    remote.ref_update_status = 422
    store = CentralConfigStore("owner", "token", request=remote)
    _, head, _ = store.head()
    with pytest.raises(ConfigStoreStaleError):
        store.commit_files(
            [("skills/one/SKILL.md", SKILL_ONE.encode())],
            "race",
            expected_head_sha=head,
        )
    assert remote.refs["main"] == head
    assert remote.snapshot() == {}


def test_commit_files_rejects_invalid_paths_duplicates_and_empty_input():
    store = CentralConfigStore("owner", "token", request=repository())
    _, head, _ = store.head()
    for changes, message in (
        ([], "message"),
        ([("skills/../escape", b"x")], "message"),
        ([("skills/ok.md", b"x"), ("skills/ok.md", b"y")], "message"),
        ([("skills/ok.md", b"x")], ""),
    ):
        with pytest.raises(ValueError):
            store.commit_files(changes, message, expected_head_sha=head)


def test_seeding_happens_once_and_later_public_changes_never_overwrite_config_skills():
    remote = repository({"caddy/prod/conf/Caddyfile": b"other config\n"})
    skill_service = service(remote)
    first = skill_service.read()
    assert first.seeded is True
    assert first.files == defaults()
    assert remote.snapshot(SKILLS_PREFIX) == {
        "skills/one/SKILL.md": SKILL_ONE.encode(),
        "skills/two/SKILL.md": SKILL_TWO.encode(),
        "skills/contract.json": defaults()["contract.json"],
    }
    assert remote.snapshot()["caddy/prod/conf/Caddyfile"] == b"other config\n"
    seed_commits = [call for call in remote.calls if call[0] == "POST" and call[1].endswith("/git/commits")]
    assert len(seed_commits) == 1
    assert seed_commits[0][2]["message"] == "Seed Shared Agent Skills from public defaults"

    changed = defaults()
    changed["one/SKILL.md"] = b"---\nname: one\ndescription: Changed public default.\n---\n\n# Changed\n"
    second = SkillsService(
        store_factory=lambda: CentralConfigStore("owner", "token", request=remote),
        defaults_loader=lambda: dict(changed),
    ).read()
    assert second.seeded is False
    assert second.files["one/SKILL.md"] == SKILL_ONE.encode()
    assert len([call for call in remote.calls if call[0] == "POST" and call[1].endswith("/git/commits")]) == 1


def test_reading_existing_skills_uses_the_git_data_api_and_does_not_seed():
    remote = repository({
        "skills/one/SKILL.md": SKILL_ONE.encode(),
        "skills/one/agents/openai.yaml": b"policy:\n  allow_implicit_invocation: true\n",
        "README.md": b"readme\n",
    })
    skill_service = service(remote)
    snapshot = skill_service.read()
    assert snapshot.seeded is False
    assert snapshot.files == {
        "one/SKILL.md": SKILL_ONE.encode(),
        "one/agents/openai.yaml": b"policy:\n  allow_implicit_invocation: true\n",
    }
    assert not [call for call in remote.calls if call[0] in ("POST", "PATCH")]


def test_launch_rejects_an_invalid_bundle_naming_config_repository_skills_and_connection():
    remote = repository({"skills/one/SKILL.md": b"# invalid\n"})
    with pytest.raises(SkillsUnavailableError) as caught:
        service(remote).load_for_launch()
    message = str(caught.value)
    assert "owner/config" in message
    assert "skills/" in message
    assert "GitHub connection check" in message
    assert "missing YAML frontmatter" in message


def test_launch_rejects_invalid_public_seed_and_keeps_nothing_in_the_config_repo():
    invalid_seed = {"one/SKILL.md": b"# no frontmatter\n"}
    remote = repository()
    with pytest.raises(SkillsUnavailableError) as caught:
        service(remote, seed=invalid_seed).load_for_launch()
    assert "config repository" in str(caught.value)
    assert "skills/" in str(caught.value)
    assert "GitHub connection check" in str(caught.value)
    assert remote.refs["main"] == "commit-1"
    assert not [call for call in remote.calls if call[0] == "POST"]


def test_missing_public_defaults_at_launch_names_the_config_repository_and_connection_check():
    missing_defaults = SkillsService(
        store_factory=lambda: CentralConfigStore("owner", "token", request=repository()),
        defaults_loader=lambda: (_ for _ in ()).throw(SkillsUnavailableError("Public defaults are missing.")),
    )
    with pytest.raises(SkillsUnavailableError) as caught:
        missing_defaults.load_for_launch()
    message = str(caught.value)
    assert "config repository" in message
    assert "skills/" in message
    assert "GitHub connection check" in message


def test_host_connection_is_named_ignores_pats_and_explains_the_connection_check(monkeypatch):
    from sandbox import host_config
    from sandbox.skills._store import default_config_store

    monkeypatch.setenv("FACTORY_BACKEND_LOCAL", "1")
    monkeypatch.setenv("GH_ORG_NAME", "env-org")
    monkeypatch.setenv("GH_TOKEN", "env-pat")
    monkeypatch.setenv("GITHUB_TOKEN", "env-pat")
    monkeypatch.setattr(host_config, "github_org", lambda: None)
    monkeypatch.setattr(host_config, "github_token", lambda: None)
    with pytest.raises(SkillsUnconfiguredError) as caught:
        default_config_store()
    message = str(caught.value)
    assert "config repository 'config'" in message
    assert "skills/" in message
    assert "GitHub connection check" in message
    assert "not configured" in message

    monkeypatch.setattr(host_config, "github_org", lambda: "acme")
    monkeypatch.setattr(host_config, "github_token", lambda: "runtime-token")
    store = default_config_store()
    assert (store.owner, store.repo, store.token) == ("acme", "config", "runtime-token")


def test_default_config_store_off_host_uses_env_and_gh_credentials(monkeypatch):
    from sandbox import env_store, host_config
    from sandbox.skills._store import default_config_store

    def host_mode_error():
        raise AssertionError("a local CLI launch must not read the Host GitHub connection")

    monkeypatch.delenv("FACTORY_BACKEND_LOCAL", raising=False)
    for variable in ("GH_TOKEN", "GITHUB_TOKEN", "GH_ORG_NAME"):
        monkeypatch.delenv(variable, raising=False)
    monkeypatch.setattr(host_config, "github_org", host_mode_error)
    monkeypatch.setattr(host_config, "github_token", host_mode_error)
    monkeypatch.setattr(env_store.shutil, "which", lambda name: None)
    with pytest.raises(SkillsUnconfiguredError):
        default_config_store()

    monkeypatch.setenv("GH_ORG_NAME", "env-org")
    monkeypatch.setenv("GH_TOKEN", "env-token")
    store = default_config_store()
    assert (store.owner, store.token) == ("env-org", "env-token")

    monkeypatch.delenv("GH_TOKEN")
    monkeypatch.setattr(env_store.shutil, "which", lambda name: "/usr/bin/gh")
    monkeypatch.setattr(
        env_store.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(returncode=0, stdout="gh-token\n"),
    )
    store = default_config_store()
    assert (store.owner, store.token) == ("env-org", "gh-token")


def test_missing_config_repository_and_store_errors_name_the_repository_and_connection_check():
    missing = CentralConfigStore(
        "owner", "token", request=lambda url, token, **kwargs: (404, {"message": "Not Found"})
    )
    with pytest.raises(SkillsUnavailableError) as caught:
        SkillsService(store_factory=lambda: missing).load_for_launch()
    message = str(caught.value)
    assert "owner/config" in message
    assert "skills/" in message
    assert "not found" in message
    assert "GitHub connection check" in message

    faulty = CentralConfigStore(
        "owner", "token", request=lambda url, token, **kwargs: (500, {"message": "down"})
    )
    with pytest.raises(SkillsUnavailableError) as caught:
        SkillsService(store_factory=lambda: faulty).load_for_launch()
    assert "owner/config" in str(caught.value)
    assert "GitHub connection check" in str(caught.value)


def test_commit_applies_one_skill_change_in_one_atomic_commit_and_returns_the_new_snapshot():
    remote = repository({
        "skills/one/SKILL.md": SKILL_ONE.encode(),
        "skills/two/SKILL.md": SKILL_TWO.encode(),
    })
    skill_service = service(remote)
    head = skill_service.read().head_sha
    updated = SKILL_ONE.replace("# One", "# One edited")
    result = skill_service.commit(
        skill="one",
        message="Edit one skill",
        expected_head_sha=head,
        changes=[("skills/one/SKILL.md", updated)],
    )
    assert result.snapshot.head_sha != head
    assert result.snapshot.files["one/SKILL.md"] == updated.encode()
    assert remote.snapshot()["skills/one/SKILL.md"] == updated.encode()
    assert remote.snapshot()["skills/two/SKILL.md"] == SKILL_TWO.encode()
    commits = [call for call in remote.calls if call[0] == "POST" and call[1].endswith("/git/commits")]
    assert len(commits) == 1 and commits[0][2]["message"] == "Edit one skill"


def test_commit_rejects_an_invalid_skill_before_committing():
    remote = repository({"skills/one/SKILL.md": SKILL_ONE.encode()})
    skill_service = service(remote)
    head = skill_service.read().head_sha
    before = len(remote.calls)
    with pytest.raises(SkillsValidationError) as caught:
        skill_service.commit(
            skill="one",
            message="Break it",
            expected_head_sha=head,
            changes=[("skills/one/SKILL.md", "---\nname: wrong\ndescription:\n---\n")],
        )
    assert any("frontmatter name must be one" in error for error in caught.value.errors)
    assert any("description is missing or empty" in error for error in caught.value.errors)
    assert remote.refs["main"] == head
    assert not [call for call in remote.calls[before:] if call[0] in ("POST", "PATCH")]


def test_commit_rejects_cross_skill_changes_stale_heads_noops_and_deleting_the_last_skill():
    remote = repository({
        "skills/one/SKILL.md": SKILL_ONE.encode(),
        "skills/two/SKILL.md": SKILL_TWO.encode(),
    })
    skill_service = service(remote)
    head = skill_service.read().head_sha
    with pytest.raises(SkillsValidationError):
        skill_service.commit(
            skill="one", message="x", expected_head_sha=head,
            changes=[("skills/two/SKILL.md", "x")],
        )
    with pytest.raises(SkillsValidationError):
        skill_service.commit(
            skill="one", message="x", expected_head_sha=head,
            changes=[("skills/one/SKILL.md", SKILL_ONE)],
        )
    with pytest.raises(SkillsValidationError):
        skill_service.commit(skill="one", message="x", expected_head_sha=head, changes=[])
    with pytest.raises(SkillsValidationError):
        skill_service.commit(
            skill="one", message="", expected_head_sha=head,
            changes=[("skills/one/SKILL.md", SKILL_ONE.replace("One", "Changed"))],
        )
    with pytest.raises(SkillsStaleError):
        skill_service.commit(
            skill="one", message="x", expected_head_sha="wrong-head",
            changes=[("skills/one/SKILL.md", SKILL_ONE.replace("One", "Changed"))],
        )

    # Delete two, keep one; then deleting the last remaining skill is refused.
    deleted = skill_service.commit(
        skill="two",
        message="Delete two",
        expected_head_sha=head,
        changes=[("skills/two/SKILL.md", None)],
    )
    assert "two/SKILL.md" not in deleted.snapshot.files
    assert remote.snapshot() == {"skills/one/SKILL.md": SKILL_ONE.encode()}
    with pytest.raises(SkillsValidationError, match="no skill directories"):
        skill_service.commit(
            skill="one",
            message="Delete the last skill",
            expected_head_sha=deleted.snapshot.head_sha,
            changes=[("skills/one/SKILL.md", None)],
        )
    assert remote.snapshot() == {"skills/one/SKILL.md": SKILL_ONE.encode()}


def test_commit_maps_a_ref_update_race_to_a_stale_conflict():
    remote = repository({"skills/one/SKILL.md": SKILL_ONE.encode()})
    skill_service = service(remote)
    head = skill_service.read().head_sha
    remote.ref_update_status = 422
    with pytest.raises(SkillsStaleError):
        skill_service.commit(
            skill="one",
            message="Race",
            expected_head_sha=head,
            changes=[("skills/one/SKILL.md", SKILL_ONE.replace("One", "Changed"))],
        )
    assert remote.snapshot() == {"skills/one/SKILL.md": SKILL_ONE.encode()}


def test_snapshot_view_groups_skill_files_and_reports_binary_and_validation_state():
    remote = repository({
        "skills/one/SKILL.md": SKILL_ONE.encode(),
        "skills/one/image.png": b"\x89PNG\r\n",
        "skills/root.json": b"{}\n",
        "skills/one/notes.md": b"# Notes\n",
    })
    snapshot = service(remote).read()
    view = snapshot_view(snapshot)
    assert view["repository"] == "owner/config"
    assert view["path"] == "skills/"
    assert [skill["name"] for skill in view["skills"]] == ["one"]
    files = {item["path"]: item for item in view["skills"][0]["files"]}
    assert files["skills/one/SKILL.md"]["content"] == SKILL_ONE
    assert files["skills/one/image.png"]["binary"] is True
    assert files["skills/one/image.png"]["content"] is None
    assert "skills/root.json" not in files
    assert validate_skills_bundle(snapshot.files) == []
    assert validate_skills_bundle({"one/SKILL.md": SKILL_ONE.encode()}) == []
