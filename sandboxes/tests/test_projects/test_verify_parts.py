"""The pieces `projects verify` is built from: atomic manifest writes, full checkout, health, gate environment, CLI."""

from __future__ import annotations

import io
import json
import stat
import tarfile
from pathlib import Path

import pytest
from projects_support import ROOT, SHA, MemoryConfigStore
from sandbox.config_store import ConfigStoreHTTPError
from sandbox.projects._checkout import extract_all, fetch_full_checkout
from sandbox.projects._cli import main as projects_main
from sandbox.projects._gate import (
    PNPM_UPGRADE_NOTE,
    CommandResult,
    GateError,
    _major,
    detect_package_manager,
    gate_environment,
    install_dependencies,
    run_command,
)
from sandbox.projects._github import ProjectGitHubError
from sandbox.projects._health import DATABASE_MIGRATIONS_HINT, HealthError, await_health, evaluate_health, fetch_health, required_checks
from sandbox.projects._manifest import FeatureConflictError, ProjectManifestError, ProjectManifestStore
from sandbox.projects._registry import load_registry
from verify_support import OWNER, REPO, Harness

A = {"version": "1.0.0", "verified_commit": SHA}
B = {"version": "1.1.0", "verified_commit": SHA}


def archive(members: dict[str, bytes | tuple[str, int]]) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as bundle:
        for name, value in members.items():
            data, mode = value if isinstance(value, tuple) else (value, 0o644)
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(data), mode
            bundle.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


def store_with_project() -> tuple[MemoryConfigStore, ProjectManifestStore]:
    memory = MemoryConfigStore()
    manifests = ProjectManifestStore(memory)
    manifests.register(REPO)
    return memory, manifests


def test_set_features_writes_every_entry_in_one_conditional_write():
    memory, manifests = store_with_project()
    manifests.set_feature(REPO, "styling", A)
    writes = len(memory.writes)
    manifests.set_features(REPO, {"web": A, "database": B}, expected={"web": None, "database": None})
    assert len(memory.writes) == writes + 1
    assert manifests.read(REPO)[1].features == {"styling": A, "web": A, "database": B}


def test_set_features_refuses_a_feature_that_changed_and_writes_nothing():
    memory, manifests = store_with_project()
    manifests.set_feature(REPO, "database", A)
    writes = len(memory.writes)
    with pytest.raises(FeatureConflictError):
        manifests.set_features(REPO, {"web": A, "database": B}, expected={"web": None, "database": None})
    assert len(memory.writes) == writes and "web" not in manifests.read(REPO)[1].features


def test_set_features_retries_when_another_feature_is_written_in_between():
    memory, manifests = store_with_project()
    real_write = memory.write
    raced = []

    def racing(path, content, message, *, expected_sha=None):
        if not raced:
            raced.append(True)
            manifests.set_feature(REPO, "styling", A)  # an independent writer gets in first
        return real_write(path, content, message, expected_sha=expected_sha)

    memory.write = racing
    manifests.set_features(REPO, {"web": B}, expected={"web": None})
    assert manifests.read(REPO)[1].features == {"styling": A, "web": B}


def test_set_features_is_a_noop_when_everything_is_already_recorded_and_validates_input():
    memory, manifests = store_with_project()
    manifests.set_features(REPO, {"web": A}, expected={"web": None})
    writes = len(memory.writes)
    assert manifests.set_features(REPO, {"web": A}, expected={"web": None}) is None
    assert len(memory.writes) == writes
    with pytest.raises(ProjectManifestError):
        manifests.set_features(REPO, {"web": {"version": "latest", "verified_commit": SHA}}, expected={"web": None})
    with pytest.raises(ProjectManifestError):
        manifests.set_features(REPO, {"web": A}, expected={})


def test_set_features_surfaces_a_store_failure_without_changing_anything():
    memory, manifests = store_with_project()
    memory.write = lambda *a, **k: (_ for _ in ()).throw(ConfigStoreHTTPError(500, {}, "x"))
    with pytest.raises(ConfigStoreHTTPError):
        manifests.set_features(REPO, {"web": A}, expected={"web": None})
    assert manifests.read(REPO)[1].features == {}


def test_the_full_checkout_keeps_lockfiles_scripts_and_modes_but_nothing_unsafe(tmp_path):
    link = tarfile.TarInfo("top/link")
    link.type, link.linkname = tarfile.SYMTYPE, "/etc/passwd"
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as bundle:
        for name, data, mode in [
            ("top/package.json", b"{}", 0o644), ("top/pnpm-lock.yaml", b"lock", 0o644),
            ("top/scripts/run.sh", b"#!/bin/sh\n", 0o4755), ("top/../escape", b"x", 0o644),
            ("/absolute", b"x", 0o644), ("top/apps/web/Dockerfile", b"FROM x\n", 0o666),
        ]:
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(data), mode
            bundle.addfile(info, io.BytesIO(data))
        bundle.addfile(link)
    extract_all(buffer.getvalue(), tmp_path / "out")
    kept = sorted(p.relative_to(tmp_path / "out").as_posix() for p in (tmp_path / "out").rglob("*") if p.is_file())
    assert kept == ["apps/web/Dockerfile", "package.json", "pnpm-lock.yaml", "scripts/run.sh"]
    assert not (tmp_path / "escape").exists() and not (tmp_path / "out" / "link").exists()
    assert (tmp_path / "out" / "scripts" / "run.sh").stat().st_mode & 0o7777 == 0o755
    assert (tmp_path / "out" / "apps" / "web" / "Dockerfile").stat().st_mode & 0o7777 == 0o644


def test_the_full_checkout_downloads_the_exact_commit_and_rejects_bad_archives(tmp_path):
    calls = []
    dest = fetch_full_checkout("org", "my-app", SHA, "tok", tmp_path / "ok",
                               lambda *args: calls.append(args) or archive({"top/package.json": b"{}"}))
    assert calls == [("org", "my-app", SHA, "tok")] and (dest / "package.json").read_text() == "{}"
    with pytest.raises(ProjectGitHubError, match="unreadable"):
        extract_all(b"not a tarball", tmp_path / "bad")
    with pytest.raises(ProjectGitHubError, match="unreadable"):  # a file where a directory is needed
        extract_all(archive({"top/a": b"x", "top/a/b": b"y"}), tmp_path / "clash")


def test_the_full_checkout_enforces_a_size_budget(tmp_path, monkeypatch):
    monkeypatch.setattr("sandbox.projects._checkout.MAX_EXTRACTED_FILES", 2)
    with pytest.raises(ProjectGitHubError, match="too large"):
        extract_all(archive({"t/a": b"1", "t/b": b"2", "t/c": b"3"}), tmp_path / "out")


def test_the_gate_environment_carries_tooling_and_no_credentials(tmp_path):
    source = {"PATH": "/usr/bin", "HOME": "/home/operator", "GH_TOKEN": "t", "AGE_PRIVATE_KEY": "k",
              "RESOURCE_PLANE_SSH_KEY": "/k", "NPM_TOKEN": "n", "HTTPS_PROXY": "http://proxy", "LANG": "C"}
    cache = tmp_path / "cache"
    env = gate_environment(tmp_path / "home", {**source, "XDG_CACHE_HOME": str(cache)})
    assert env == {"PATH": "/usr/bin", "HTTPS_PROXY": "http://proxy", "LANG": "C", "HOME": str(tmp_path / "home"),
                   "CI": "1", "NEXT_TELEMETRY_DISABLED": "1", "COREPACK_ENABLE_DOWNLOAD_PROMPT": "0",
                   "COREPACK_HOME": str(cache / "software-factory" / "corepack")}


def test_the_gate_keeps_a_private_corepack_cache_outside_the_throwaway_home(tmp_path):
    home = tmp_path / "throwaway"
    cache_root = tmp_path / "xdg"
    env = gate_environment(home, {"XDG_CACHE_HOME": str(cache_root), "HOME": "/home/operator"})
    corepack = Path(env["COREPACK_HOME"])
    assert corepack == cache_root / "software-factory" / "corepack" and corepack.is_dir()
    assert stat.S_IMODE(corepack.stat().st_mode) == 0o700
    assert home not in corepack.parents and env["HOME"] == str(home)
    assert gate_environment(home, {"XDG_CACHE_HOME": str(cache_root)})["COREPACK_HOME"] == str(corepack)  # reuse
    default = gate_environment(home, {"HOME": str(tmp_path / "operator")})  # no XDG_CACHE_HOME: ~/.cache
    assert default["COREPACK_HOME"] == str(tmp_path / "operator" / ".cache" / "software-factory" / "corepack")


def test_an_operator_set_corepack_home_is_kept(tmp_path):
    env = gate_environment(tmp_path / "home", {"COREPACK_HOME": "/opt/corepack", "XDG_CACHE_HOME": str(tmp_path / "xdg")})
    assert env["COREPACK_HOME"] == "/opt/corepack" and not (tmp_path / "xdg").exists()


def test_an_uncreatable_corepack_cache_leaves_corepack_home_unset(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    assert "COREPACK_HOME" not in gate_environment(tmp_path / "home", {"XDG_CACHE_HOME": str(blocker)})


def test_the_version_is_read_from_the_last_non_empty_line():
    banner = ("! Corepack is about to download https://registry.npmjs.org/pnpm/-/pnpm-12.25.1.tgz\n"
              "Downloading the pnpm 12.25.1 binary for linux-x64...\n12.25.1\n\n")
    assert _major(banner) == 12 and _major("v11.3.0") == 11
    assert _major("Downloading the pnpm 12.25.1 binary...\n") is None and _major("") is None


def test_install_stops_with_the_tail_when_the_output_has_no_version_line(tmp_path):
    (tmp_path / "pnpm-lock.yaml").write_text("")
    manager = detect_package_manager(tmp_path)
    with pytest.raises(GateError, match=r"Cannot run `pnpm --version` here: Downloading pnpm"):
        install_dependencies(tmp_path, manager, lambda *args: CommandResult(0, "Downloading pnpm...\n"), {}, lambda s: None)


def test_the_real_runner_captures_output_and_reports_a_missing_tool(tmp_path):
    ok = run_command(["python3", "-c", "import sys; print('out'); print('err', file=sys.stderr); sys.exit(3)"],
                     tmp_path, {"PATH": "/usr/bin:/bin"})
    assert ok.returncode == 3 and "out" in ok.output and "err" in ok.output
    assert run_command(["no-such-tool-xyz"], tmp_path, {"PATH": "/usr/bin"}).returncode == 127
    assert run_command(["sleep", "5"], tmp_path, {"PATH": "/usr/bin:/bin"}, timeout=0.2).returncode == 124
    assert "pnpm 12" in PNPM_UPGRADE_NOTE


def test_health_reads_only_the_checks_the_features_need():
    required = required_checks(["web", "database", "object-storage", "auth"])
    assert required == {"database": "database", "object-storage": "storage"}
    body = {"status": "degraded", "checks": {"database": "ok", "storage": "ok", "mailer": "unavailable"}}
    assert evaluate_health(body, required).passed
    assert evaluate_health({"status": "ok"}, {}).passed
    assert list(evaluate_health({"checks": {"database": "ok"}}, required).failures) == ["object-storage"]


def test_health_retries_then_gives_up_with_the_last_reason():
    sleeps = []
    attempts = iter([HealthError("refused"), {"checks": {"database": "unavailable"}}, {"checks": {"database": "unavailable"}}])

    def fetch(url):
        item = next(attempts)
        if isinstance(item, Exception):
            raise item
        return item

    outcome = await_health("https://x/api/health", {"database": "database"}, fetch=fetch, attempts=3, delay=2, sleep=sleeps.append)
    assert not outcome.passed and outcome.failures == {"database": f"checks.database is 'unavailable', not 'ok'. {DATABASE_MIGRATIONS_HINT}"}
    assert sleeps == [2, 2]


def test_a_failing_database_check_names_the_migrations_and_other_checks_do_not():
    required = required_checks(["database", "object-storage"])
    outcome = evaluate_health({"checks": {"database": "unavailable", "storage": "unavailable"}}, required)
    assert "migrate" in outcome.failures["database"] and "migrations have not been applied" in outcome.failures["database"]
    assert outcome.failures["database"].startswith("checks.database is 'unavailable', not 'ok'")
    assert outcome.failures["object-storage"] == "checks.storage is 'unavailable', not 'ok'"
    # A body without the key says what is missing; the migrations hint is for a check that reported a failure.
    assert evaluate_health({"checks": {}}, {"database": "database"}).failures == {"database": "the health route reports no checks.database"}
    assert evaluate_health({"checks": {"database": "ok"}}, {"database": "database"}).failures == {}


def test_the_health_request_is_https_only_and_does_not_follow_redirects():
    with pytest.raises(HealthError, match="https"):
        fetch_health("http://my-app.example.test/api/health")


def test_the_registry_computes_the_release_url_of_each_packaged_feature():
    registry = load_registry(ROOT / "app-template")
    assert registry.tarball_url("web", "1.0.0") == (
        "https://github.com/YoungMahesh/software-factory/releases/download/app-template/web/v1.0.0/web-1.0.0.tgz")
    assert registry.tarball_url("database", "1.0.0").endswith("/app-template/db/v1.0.0/db-1.0.0.tgz")
    assert registry.tarball_url("mobile", "1.0.0") is None and registry.tarball_url("nope", "1.0.0") is None


def test_app_template_repository_overrides_the_distribution_repository(monkeypatch):
    monkeypatch.setenv("APP_TEMPLATE_REPOSITORY", "sFactory0/software-factory")
    registry = load_registry(ROOT / "app-template")
    assert registry.distribution.repository == "sFactory0/software-factory"
    assert registry.tarball_url("web", "1.0.0").startswith(
        "https://github.com/sFactory0/software-factory/releases/download/")


def test_the_verify_command_is_wired_into_projects(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("GH_TOKEN", "t")
    monkeypatch.setenv("GH_ORG_NAME", OWNER)
    harness = Harness(tmp_path)
    monkeypatch.setattr("sandbox.projects._verify_cli.build_deps", lambda owner, repo, token: harness.deps)
    status = projects_main(["verify", REPO, "database", "--acknowledge-test-failures"],
                           receipt_store=harness.receipts)
    out = capsys.readouterr().out
    assert status == 0 and list(harness.recorded()) == ["database"]
    assert out.rstrip().splitlines()[-1].strip().startswith("database")
    assert "--acknowledge-test-failures was passed" in out
    assert any("--acknowledge-test-failures is set" in line for line in harness.said)


def test_a_failed_verify_exits_non_zero_and_its_last_lines_are_the_per_feature_result(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("GH_TOKEN", "t")
    monkeypatch.setenv("GH_ORG_NAME", OWNER)
    harness = Harness(tmp_path, files={"package.json": json.dumps({"scripts": {}}), "pnpm-lock.yaml": ""})
    monkeypatch.setattr("sandbox.projects._verify_cli.build_deps", lambda owner, repo, token: harness.deps)
    assert projects_main(["verify", REPO]) == 1
    lines = capsys.readouterr().out.rstrip().splitlines()
    assert lines[-2] == "Per-feature result:" and lines[-1].startswith("  (no feature was recorded")
    assert harness.manifest_unchanged()
