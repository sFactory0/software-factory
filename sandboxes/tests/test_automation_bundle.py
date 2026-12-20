"""Committed-changes-only automation bundle rules and host-side artifact transfer."""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
from types import SimpleNamespace

import pytest

from sandbox.automation_runtime import RuntimeExecutor
from sandbox.automation_runtime._state import build_prompt
from sandbox.automations._bundle import (
    BundleArtifact,
    CredentialPathError,
    InvalidBundleError,
    MissingCommitError,
    artifact_directory,
    bundle_script,
    collect_bundle,
    credential_path,
    refuse_credential_paths,
    validate_artifact,
)

from automation_artifact_support import make_artifact

RUN_ID = "1" * 32


def _git(cwd, *args):
    return subprocess.run(
        ["git", "-C", str(cwd), *map(str, args)],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def _commit(workspace, message):
    _git(workspace, "add", "-A")
    _git(workspace, "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
         "commit", "-qm", message)
    return _git(workspace, "rev-parse", "HEAD")


def _repository(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    _git(workspace, "init", "-q")
    (workspace / "README.md").write_text("baseline\n")
    base = _commit(workspace, "Base")
    return workspace, base


class LocalContainer:
    def __init__(self, workspace, output):
        self.workspace = workspace
        self.output = Path(output)
        self.output.mkdir(parents=True, exist_ok=True)
        self.stages = []

    def stage(self, _image, argv, **_kwargs):
        self.stages.append(argv)
        script = argv[-1].replace("/workspace", str(self.workspace))
        script = script.replace("/output", str(self.output))
        return subprocess.run(["/bin/sh", "-c", script], capture_output=True, text=True)


def _executor(tmp_path):
    value = RuntimeExecutor.__new__(RuntimeExecutor)
    value.factory_store = SimpleNamespace(root_dir=tmp_path)
    value._remaining = lambda _run: 60
    value._check = lambda *_args: None
    return value


def _run(run_id=RUN_ID, publication_id=None):
    return SimpleNamespace(id=run_id, publication_id=publication_id)


def test_bundle_contains_only_committed_changes_and_leaves_dirty_work_uncommitted(tmp_path):
    workspace, base = _repository(tmp_path)
    (workspace / "committed.txt").write_text("committed improvement\n")
    head = _commit(workspace, "Agent commit")
    (workspace / "README.md").write_text("uncommitted dirty edit\n")
    (workspace / "untracked.txt").write_text("never bundled\n")
    container = LocalContainer(workspace, tmp_path / "output")
    artifact = _executor(tmp_path)._bundle(container, "image", _run(), 1, base)
    assert isinstance(artifact, BundleArtifact)
    assert artifact.base_commit == base and artifact.head_commit == head
    assert artifact.path == tmp_path / "automations" / "runs" / RUN_ID / "artifacts" / "result.bundle"
    metadata = json.loads((artifact.path.parent / "bundle.json").read_text())
    assert metadata == {
        "schema": 1,
        "run_id": RUN_ID,
        "publication_id": RUN_ID,
        "base_commit": base,
        "head_commit": head,
        "bundle": "result.bundle",
        "size_bytes": artifact.size_bytes,
        "sha256": artifact.sha256,
    }
    assert _git(workspace, "rev-parse", "HEAD") == head
    status = _git(workspace, "status", "--porcelain")
    assert "README.md" in status and "untracked.txt" in status
    verify = tmp_path / "verify"
    verify.mkdir()
    _git(verify, "init", "-q")
    _git(verify, "fetch", "-q", str(workspace), "HEAD")
    _git(verify, "fetch", "-q", str(artifact.path), "HEAD")
    assert _git(verify, "rev-list", "--count", f"{base}..FETCH_HEAD") == "1"
    assert _git(verify, "show", "FETCH_HEAD:committed.txt").strip() == "committed improvement"
    assert _git(verify, "show", "FETCH_HEAD:README.md").strip() == "baseline"
    with pytest.raises(subprocess.CalledProcessError):
        _git(verify, "show", "FETCH_HEAD:untracked.txt")


def test_prompt_instructs_agent_to_commit_and_not_rely_on_untracked_files():
    task = SimpleNamespace(prompt="Implement the change", skill="")
    prompt = build_prompt(task, [])
    assert "Commit your completed work" in prompt
    assert "only committed changes are bundled and published" in prompt
    assert "untracked files are never included" in prompt
    assert "do not commit credentials" in prompt


def test_untracked_and_dirty_only_work_produces_no_change(tmp_path):
    workspace, base = _repository(tmp_path)
    (workspace / "README.md").write_text("dirty\n")
    (workspace / "untracked.txt").write_text("not committed\n")
    container = LocalContainer(workspace, tmp_path / "output")
    assert _executor(tmp_path)._bundle(container, "image", _run(), 1, base) is None
    assert not artifact_directory(tmp_path, RUN_ID).exists()


def test_empty_commit_with_no_tree_diff_produces_no_change(tmp_path):
    workspace, base = _repository(tmp_path)
    _git(workspace, "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
         "commit", "--allow-empty", "-qm", "Empty")
    container = LocalContainer(workspace, tmp_path / "output")
    assert _executor(tmp_path)._bundle(container, "image", _run(), 1, base) is None


@pytest.mark.parametrize(
    "path",
    [
        ".env",
        ".env.local",
        "apps/web/.env",
        "apps/web/.env.production",
        ".git/env-vault/default.env",
        "service/env-vault/key",
        ".secrets/token",
        ".credentials.json",
        ".claude.json",
        ".codex/auth.json",
        ".codex-profile-2/auth.json",
        ".claude-profile/.credentials.json",
        ".config/opencode/opencode.env",
        ".config/sops/age/keys.txt",
        ".local/share/opencode/state.db",
        ".gemini/antigravity-cli/antigravity-oauth-token",
        ".antigravity-acp/token",
        ".opencode/bin/opencode",
        ".t3/userdata/providers/codex/auth.json",
        "opencode.env",
        "profiles/codex/auth.json",
        "userdata/2/credentials.json",
    ],
)
def test_explicit_credential_paths_are_refused(path):
    assert credential_path(path) is True
    with pytest.raises(CredentialPathError, match="credential paths"):
        refuse_credential_paths([path])


@pytest.mark.parametrize(
    "path",
    [
        ".env.example",
        "apps/web/.env.production.example",
        "docs/credentials.md",
        "src/credentials.json",
        "src/auth.json",
        "README.md",
    ],
)
def test_safe_documentation_and_example_paths_are_allowed(path):
    assert credential_path(path) is False
    refuse_credential_paths([path])


@pytest.mark.parametrize("path", [".env", ".codex/auth.json", ".config/opencode/opencode.env"])
def test_bundle_refuses_committed_credential_paths_without_transferring(tmp_path, path):
    workspace, base = _repository(tmp_path)
    target = workspace / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("credential value that must never publish\n")
    _commit(workspace, "Agent commit with credential")
    container = LocalContainer(workspace, tmp_path / "output")
    with pytest.raises(CredentialPathError, match="credential paths"):
        _executor(tmp_path)._bundle(container, "image", _run(), 1, base)
    assert not (artifact_directory(tmp_path, RUN_ID) / "result.bundle").exists()
    assert not (artifact_directory(tmp_path, RUN_ID) / "bundle.json").exists()


def test_committed_env_example_is_safe_and_bundled(tmp_path):
    workspace, base = _repository(tmp_path)
    (workspace / ".env.example").write_text("EXAMPLE_ONLY=placeholder\n")
    commit = _commit(workspace, "Document environment example")
    container = LocalContainer(workspace, tmp_path / "output")
    artifact = _executor(tmp_path)._bundle(container, "image", _run(), 1, base)
    assert artifact.head_commit == commit
    verify = tmp_path / "verify"
    verify.mkdir()
    _git(verify, "init", "-q")
    _git(verify, "fetch", "-q", str(workspace), "HEAD")
    _git(verify, "fetch", "-q", str(artifact.path), "HEAD")
    assert _git(verify, "show", "FETCH_HEAD:.env.example").strip() == "EXAMPLE_ONLY=placeholder"


def test_missing_base_and_head_fail_with_named_safe_errors(tmp_path):
    workspace, base = _repository(tmp_path)
    (workspace / "change.txt").write_text("change\n")
    _commit(workspace, "Agent commit")
    container = LocalContainer(workspace, tmp_path / "output")
    with pytest.raises(MissingCommitError, match="base commit is unavailable"):
        _executor(tmp_path)._bundle(container, "image", _run(), 1, "f" * 40)
    with pytest.raises(MissingCommitError, match="base commit is unavailable"):
        bundle_script("$(touch /tmp/unsafe)")
    _git(workspace, "checkout", "-q", "--orphan", "unborn")
    with pytest.raises(MissingCommitError, match="HEAD commit is unavailable"):
        _executor(tmp_path)._bundle(container, "image", _run(), 1, base)


def test_base_not_ancestor_of_head_fails_with_named_safe_error(tmp_path):
    workspace, base = _repository(tmp_path)
    _git(workspace, "checkout", "-q", "--orphan", "unrelated")
    _git(workspace, "rm", "-q", "-rf", ".")
    (workspace / "unrelated.txt").write_text("unrelated\n")
    _commit(workspace, "Unrelated root")
    container = LocalContainer(workspace, tmp_path / "output")
    with pytest.raises(MissingCommitError, match="not an ancestor"):
        _executor(tmp_path)._bundle(container, "image", _run(), 1, base)


def test_sandbox_transfer_seam_writes_validated_host_artifact_metadata(tmp_path):
    workspace, base = _repository(tmp_path)
    (workspace / "change.txt").write_text("change\n")
    head = _commit(workspace, "Agent commit")
    source = LocalContainer(workspace, tmp_path / "remote-output")
    _executor(tmp_path)._bundle(source, "image", _run(), 1, base)
    remote = tmp_path / "remote-output"

    class SandboxContainer:
        def transfer_artifact(self, name, destination):
            (Path(destination)).write_bytes((remote / name).read_bytes())

    artifact = collect_bundle(SandboxContainer(), tmp_path, _run(publication_id="p" * 32), base)
    assert artifact.head_commit == head
    assert artifact.path.parent == artifact_directory(tmp_path, RUN_ID)
    metadata = json.loads((artifact.path.parent / "bundle.json").read_text())
    assert metadata["publication_id"] == "p" * 32
    published_run = SimpleNamespace(id=RUN_ID, publication_id="p" * 32)
    assert validate_artifact(artifact, published_run, base) == artifact


def test_validate_artifact_rejects_tampering_and_wrong_location(tmp_path):
    run = _run()
    artifact = make_artifact(tmp_path, run)
    assert validate_artifact(artifact, run, "a" * 40) == artifact
    artifact.path.write_bytes(b"tampered bundle bytes")
    with pytest.raises(InvalidBundleError, match="metadata"):
        validate_artifact(artifact, run, "a" * 40)
    outside = tmp_path / "result.bundle"
    outside.write_bytes(artifact.path.read_bytes())
    misplaced = BundleArtifact(
        outside, artifact.run_id, artifact.base_commit, artifact.head_commit,
        artifact.size_bytes, artifact.sha256,
    )
    with pytest.raises(InvalidBundleError, match="host run artifact directory"):
        validate_artifact(misplaced, run, "a" * 40)
    other = _run(run_id="2" * 32)
    with pytest.raises(InvalidBundleError, match="does not belong"):
        validate_artifact(artifact, other, "a" * 40)
