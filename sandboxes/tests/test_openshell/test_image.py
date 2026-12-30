from __future__ import annotations

import os
import shutil
import subprocess
import tarfile
import io
from pathlib import Path

import pytest
import yaml

from sandbox.openshell._image import (
    DEFAULT_LAYERS,
    build_context,
    dockerfile,
    environment_fingerprint,
    local_image_tag,
    policy_text,
    published_repository,
    published_tag,
)

pytestmark = pytest.mark.slow_sandbox


def test_dockerfile_is_the_one_shared_environment_for_both_backends():
    text = dockerfile(layers=("t3_opencode", "t3_runtime", "modal_tooling"))
    for expected in (
        "FROM ubuntu:24.04",
        "t3-0.1.15-linux-x64.tar.gz",
        "https://nodejs.org/dist/v24.24.0/node-v24.24.0-linux-x64.tar.gz",
        "dde10a3a9dc4b3a942ecd0aef322dd9ed3ad869eebe7988cfba8101efd6ea937",
        "https://github.com/cli/cli/releases/download/v2.97.0/gh_2.97.0_linux_amd64.tar.gz",
        "a2c9b8497e1f85b1ad0dfcb78b5a622e098801b8e461e459e88e1ee12f018112",
        "install -D -m 0755 /tmp/gh_2.97.0_linux_amd64/bin/gh /usr/bin/gh",
        "codex-0.171.0.tgz",
        "npm install -g /tmp/codex.tgz",
        "/usr/local/bin/t3",
        "COPY factory /tmp/factory",
        "ENV HOME=/root",
        "install -D -m 0755 /tmp/factory/shared/t3-wrapper.sh /usr/local/bin/t3",
        "install -D -m 0755 /tmp/factory/shared/provider_setup.py /usr/local/lib/factory/provider_setup.py",
        "ln -sf /usr/local/lib/factory/provider_setup.py /usr/local/bin/factory-provider-setup 2>/dev/null || true",
        "libatomic1",
        "useradd --create-home",
        "chown -R 1000:1000 /sandbox",
        "/sandbox/.startup/openshell-startup.sh",
        "docker.io",
        "ssh-keygen -A",
    ):
        assert expected in text
    assert "USER 1000:1000" in text
    assert "deb.nodesource.com" not in text
    assert "/opt/t3/t3 browser setup" not in text
    # Playwright is the companion image of ADR 0231, not a layer of the environment image.
    assert "playwright" not in text.lower()


def _run_blocks(text: str) -> list[str]:
    return text.split("\nRUN ")[1:]


def test_each_image_group_is_one_committed_run():
    text = dockerfile()
    assert len(_run_blocks(text)) == 5  # setup, home, opencode, T3 runtime, sandbox home
    assert "chmod -R 777" not in text


def test_transient_downloads_and_caches_are_gone_before_commit():
    text = dockerfile(layers=("t3_runtime", "modal_tooling"))
    t3 = next(block for block in _run_blocks(text) if "t3.tar.gz" in block)
    for expected in ("curl -fsSL", "sha256sum -c -", "tar -xzf", "rm -f /tmp/t3.tar.gz"):
        assert expected in t3
    assert "mkdir -p /root/.t3/userdata" in t3
    assert "rm -rf /root/.npm /tmp/npm-cache" in text
    # The base installs' uv cache is removed in the RUN that filled it, not in a later layer (ADR 0231).
    assert "rm -rf /var/lib/apt/lists/* /tmp/uv-cache" in text
    assert "rm -rf /root/.cache/pip /tmp/pip-cache" in text


def test_the_environment_image_carries_no_playwright_cache():
    text = dockerfile(layers=("t3_runtime", "modal_tooling"))
    assert "PLAYWRIGHT_BROWSERS_PATH" not in text
    assert "/opt/ms-playwright" not in text
    assert "playwright install" not in text


def test_openshell_startup_disables_chromes_sandbox():
    startup = Path(__file__).parents[2] / "shared" / "openshell-startup.sh"
    assert 'T3CODE_SERVER_BROWSER_SANDBOX="${T3CODE_SERVER_BROWSER_SANDBOX:-0}"' in startup.read_text()


def test_openshell_policy_allows_the_pty_devices_t3_needs():
    policy = yaml.safe_load((Path(__file__).parents[2] / "shared" / "openshell-policy.yaml").read_text())
    read_write = set(policy["filesystem_policy"]["read_write"])
    assert {"/dev/pts", "/dev/ptmx"} <= read_write


def test_dockerfile_puts_the_sandbox_user_in_the_tty_group():
    text = dockerfile(layers=("t3_runtime",))
    assert "usermod -aG tty sandbox" in text


def test_the_policy_can_reach_the_factory_token_endpoint():
    text = policy_text(factory_host="https://factory.example.com")
    assert "factory_host:" in text
    assert "host: factory.example.com" in text
    assert "/usr/local/bin/git-credential-factory" in text
    assert "factory.example.com" not in policy_text()


@pytest.fixture(scope="module")
def build_context_payload() -> bytes:
    """One real build context for this module. The archive tests check its file set, which no layer selection changes."""
    return build_context()


def test_build_context_carries_the_dockerfile_and_every_staged_tree(build_context_payload):
    with tarfile.open(fileobj=io.BytesIO(build_context_payload), mode="r:gz") as archive:
        names = set(archive.getnames())
    assert "Dockerfile" in names
    assert "factory/shared/startup.sh" in names
    assert "factory/shared/openshell-startup.sh" in names
    assert "factory/shared/openshell-policy.yaml" not in names
    assert "factory/shared/image/manifest.yaml" in names
    assert "factory/scripts/setup.sh" in names
    assert "factory/app-template/base/package.json" in names
    assert "factory/sandboxes/sandbox/__init__.py" in names


def test_a_local_tag_is_named_by_the_registry_digest():
    assert local_image_tag("sha256:" + "ab" * 32) == "software-factory-environment:" + "ab" * 32


def test_the_build_context_holds_no_bytecode_or_os_metadata(build_context_payload):
    with tarfile.open(fileobj=io.BytesIO(build_context_payload), mode="r:gz") as archive:
        names = archive.getnames()
    assert not [name for name in names if "__pycache__" in name or name.endswith((".pyc", ".DS_Store"))]


def test_the_fingerprint_follows_content_and_permissions_and_ignores_bytecode(tmp_path):
    shared = tmp_path / "shared"
    shared.mkdir()
    startup = shared / "openshell-startup.sh"
    startup.write_text("echo one\n", encoding="utf-8")
    startup.chmod(0o755)
    sources = ((shared, "shared"),)
    first = environment_fingerprint(sources=sources)

    (shared / "__pycache__").mkdir()
    (shared / "__pycache__" / "helper.cpython-312.pyc").write_bytes(b"bytecode")
    assert environment_fingerprint(sources=sources) == first

    startup.write_text("echo two\n", encoding="utf-8")
    changed = environment_fingerprint(sources=sources)
    assert changed != first

    startup.chmod(0o644)
    assert environment_fingerprint(sources=sources) != changed


def test_a_directory_outside_git_hashes_every_file_it_holds(tmp_path):
    shared = tmp_path / "shared"
    shared.mkdir()
    (shared / "startup.sh").write_text("echo one\n", encoding="utf-8")
    sources = ((shared, "shared"),)
    first = environment_fingerprint(sources=sources)

    (shared / "extra.sh").write_text("echo two\n", encoding="utf-8")

    assert environment_fingerprint(sources=sources) != first


# A git checkout in a controlled environment: no operator git configuration can change what the fixture commits.
_GIT_ENV = {"PATH": os.environ.get("PATH", ""), "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}


def _checkout(root: Path, files: dict[str, str]) -> Path:
    """A git repository whose only commit holds `files`."""
    root.mkdir(parents=True)
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")
    identity = ["-c", "user.name=fixture", "-c", "user.email=fixture@example.test", "-c", "commit.gpgsign=false"]
    for args in (["init", "-q"], ["add", "--all"], [*identity, "commit", "-q", "-m", "fixture"]):
        subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, env=_GIT_ENV)
    return root


def test_untracked_and_ignored_files_never_change_a_checkout_fingerprint(tmp_path):
    repo = _checkout(tmp_path / "repo", {"shared/startup.sh": "echo one\n", ".gitignore": "dist/\n"})
    shared = repo / "shared"
    sources = ((shared, "shared"),)
    first = environment_fingerprint(sources=sources)

    (shared / "dist").mkdir()
    (shared / "dist" / "bundle.js").write_text("build output\n", encoding="utf-8")
    (shared / "notes.txt").write_text("written but not committed\n", encoding="utf-8")
    assert environment_fingerprint(sources=sources) == first

    (shared / "startup.sh").write_text("echo two\n", encoding="utf-8")
    assert environment_fingerprint(sources=sources) != first


def test_a_clean_checkout_fingerprints_like_a_copy_of_its_files(tmp_path):
    repo = _checkout(
        tmp_path / "repo",
        {"shared/startup.sh": "echo one\n", "shared/skills/tool/run.py": "print('ok')\n"},
    )
    copy = tmp_path / "export" / "shared"
    shutil.copytree(repo / "shared", copy)

    assert environment_fingerprint(sources=((repo / "shared", "shared"),)) == environment_fingerprint(
        sources=((copy, "shared"),)
    )


def test_skills_are_not_baked_into_the_image_context_or_fingerprint(tmp_path):
    shared = tmp_path / "shared"
    (shared / "skills" / "tool").mkdir(parents=True)
    (shared / "startup.sh").write_text("echo start\n", encoding="utf-8")
    (shared / "skills" / "tool" / "run.py").write_text("print('ok')\n", encoding="utf-8")
    sources = ((shared, "shared"),)
    first = environment_fingerprint(sources=sources)
    assert "agents/skills" not in dockerfile()
    assert "shared/skills" not in dockerfile()
    with tarfile.open(fileobj=io.BytesIO(build_context()), mode="r:gz") as archive:
        assert not [name for name in archive.getnames() if "shared/skills" in name]
    (shared / "skills" / "tool" / "run.py").write_text("print('changed')\n", encoding="utf-8")
    (shared / "skills" / "tool" / "new.py").write_text("print('new')\n", encoding="utf-8")
    assert environment_fingerprint(sources=sources) == first


def test_the_fingerprint_names_the_layer_set_so_a_modal_variant_is_a_different_image(repository_fingerprint):
    assert repository_fingerprint(layers=DEFAULT_LAYERS) != repository_fingerprint(layers=(*DEFAULT_LAYERS, "modal_tooling"))
    assert repository_fingerprint() == repository_fingerprint(layers=DEFAULT_LAYERS)


def test_published_names_use_the_lowercase_owner_and_the_fingerprint(repository_fingerprint):
    assert published_repository("Example-Owner") == "docker.io/example-owner/software-factory-environment"
    tag = published_tag()
    assert tag == f"env-{repository_fingerprint()}"
    assert len(tag) == len("env-") + 64


def test_editing_the_runtime_policy_selects_no_new_image(tmp_path):
    shared = tmp_path / "shared"
    shared.mkdir()
    (shared / "openshell-startup.sh").write_text("echo start\n", encoding="utf-8")
    policy = shared / "openshell-policy.yaml"
    policy.write_text("version: 1\n", encoding="utf-8")
    sources = ((shared, "shared"),)
    first = environment_fingerprint(sources=sources)

    policy.write_text("version: 2\n", encoding="utf-8")

    assert environment_fingerprint(sources=sources) == first


def test_the_policy_is_the_shared_openshell_policy_file():
    shared_policy = Path(__file__).parents[2] / "shared" / "openshell-policy.yaml"
    assert policy_text() == shared_policy.read_text(encoding="utf-8")


def test_a_checkout_names_the_same_directories_the_image_copies():
    from shared.image import _dockerfile

    repository = Path(__file__).resolve().parents[3]
    expected = [(path.resolve(), target) for path, target in _dockerfile._context_sources()]
    actual = [(path.resolve(), target) for path, target in _dockerfile.checkout_context_sources(repository)]
    assert actual == expected
