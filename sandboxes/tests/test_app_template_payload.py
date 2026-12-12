"""Payload files of the factory packages: what they ship, that the registry lists exactly that, and that sync copies it.

Spec: ADR 0137 decision 3 (payload files), ADR 0139 (migrate service, local Postgres at the Resource Plane's major version).
"""

from __future__ import annotations

import io
import json
import re
import shutil
import subprocess
import tarfile
from pathlib import Path

import pytest
import yaml
from sandbox.projects._cli import main as projects_main

from sandbox.projects._registry import load_registry
from sandbox.projects._sync import sync_project

REPO = Path(__file__).resolve().parents[2]
TEMPLATE = REPO / "app-template"
FEATURES: dict[str, dict] = json.loads((TEMPLATE / "features.json").read_text(encoding="utf-8"))["features"]
WITH_PAYLOAD = {fid: entry for fid, entry in FEATURES.items() if entry["payload"]}
ASSERT_PREBUILT = TEMPLATE / "scripts" / "assert-prebuilt.mjs"


def payload_dir(feature_id: str) -> Path:
    return TEMPLATE / FEATURES[feature_id]["source"] / "payload"


def shipped(feature_id: str) -> set[str]:
    folder = payload_dir(feature_id)
    return {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()}


def text(feature_id: str, path: str) -> str:
    return (payload_dir(feature_id) / path).read_text(encoding="utf-8")


def test_the_features_with_payload_files_are_the_ones_adr_0137_names():
    assert set(WITH_PAYLOAD) == {"web", "database", "object-storage"}
    assert set(FEATURES["web"]["payload"]) == {"Dockerfile", ".dockerignore", "docker-compose.yml", "pnpm-workspace.yaml", ".github/workflows/factory-image.yml"}
    assert set(FEATURES["database"]["payload"]) == {"apps/web/drizzle.config.ts", "docker-compose.db.yml"}


@pytest.mark.parametrize("feature_id", sorted(WITH_PAYLOAD))
def test_the_registry_lists_exactly_the_files_the_package_ships(feature_id):
    assert set(FEATURES[feature_id]["payload"]) == shipped(feature_id)


@pytest.mark.parametrize("feature_id", sorted(WITH_PAYLOAD))
def test_the_package_includes_its_payload_folder_in_the_tarball(feature_id):
    manifest = json.loads((TEMPLATE / FEATURES[feature_id]["source"] / "package.json").read_text(encoding="utf-8"))
    assert "payload" in manifest["files"]


def test_the_web_dockerfile_uses_pnpm_12_with_a_frozen_lockfile_and_no_per_project_edit_points():
    dockerfile = text("web", "Dockerfile")
    assert re.search(r"corepack prepare pnpm@12\.\d+\.\d+ --activate", dockerfile)
    assert "pnpm install --frozen-lockfile" in dockerfile
    assert not re.search(r"\|\|\s*pnpm install|else pnpm install", dockerfile), "an install without the lockfile is not allowed"
    assert "--filter ./apps/web" in dockerfile, "select the web workspace by path: its package name belongs to the project"
    assert "@repo/web" not in dockerfile
    assert "NPM_TOKEN" not in dockerfile and "NODE_AUTH_TOKEN" not in dockerfile and ".npmrc" not in dockerfile
    assert not re.findall(r"^ARG (\w+)", dockerfile, flags=re.MULTILINE), "web image builds need no per-environment arguments"
    assert "NEXT_PUBLIC_APP_URL" not in dockerfile and "EXPO_PUBLIC_API_URL" not in dockerfile


def test_the_web_compose_file_has_the_web_service_and_the_migrate_profile_service():
    compose = text("web", "docker-compose.yml")
    assert re.search(r"^  web:", compose, flags=re.MULTILINE)
    migrate = compose[compose.index("  migrate:"):]
    assert "profiles:\n      - migrate" in migrate, "deploy-app runs it with --profile migrate"
    assert '"node", "scripts/migrate.mjs"' in migrate
    assert "working_dir: /app/apps/web" in migrate
    assert "target: runner" in migrate
    dockerfile = text("web", "Dockerfile")
    assert "next/dist/compiled/@vercel/nft" in dockerfile
    assert "nodeFileTrace([entry]" in dockerfile
    assert "path.join(path.dirname(dbPackage), 'migrations')" in dockerfile, "factory SQL is loaded relative to @repo/db at runtime"
    assert "tar -cf /tmp/migrate-files.tar" in dockerfile
    assert "COPY --from=builder /tmp/migrate-files.tar /tmp/migrate-files.tar" in dockerfile
    assert "COPY --from=builder /app/node_modules ./node_modules" not in dockerfile
    assert "COPY --from=builder /app/apps/web/node_modules ./apps/web/node_modules" not in dockerfile
    assert "COPY --from=builder /app/apps/web/drizzle ./apps/web/drizzle" in dockerfile
    assert "@repo/web" not in compose
    assert not re.search(r"(PASSWORD|SECRET|TOKEN)\s*[:=]\s*[^\s$]", compose), "no literal credential in a synced file"


def test_the_web_workspace_file_is_a_pnpm_12_workspace_with_an_explicit_build_policy():
    workspace = yaml.safe_load(text("web", "pnpm-workspace.yaml"))
    assert workspace["packages"] == ["apps/*", "packages/*"]
    # pnpm 12.25.1 reports undecided scripts and exits 0, skipping them; the old keys are no longer read.
    assert workspace["allowBuilds"]["esbuild"] is True
    assert not {"onlyBuiltDependencies", "ignoredBuiltDependencies"} & set(workspace)


@pytest.mark.parametrize("feature_id", sorted(WITH_PAYLOAD))
def test_the_template_base_keeps_no_copy_of_a_payload_file(feature_id):
    """The package's payload is the one copy: `create-app` writes it into the project (ADR 0137, decision 3)."""
    for path in FEATURES[feature_id]["payload"]:
        for starter in ("base", "apps/web/base", "apps/web/glue-db", "apps/web/glue-auth"):
            assert not (TEMPLATE / starter / path).exists(), f"{starter}/{path} duplicates the {feature_id} payload"


def test_the_local_postgres_definition_uses_the_resource_planes_major_version():
    resource_plane = (REPO / "resource-plane" / "docker-compose.yml").read_text(encoding="utf-8")
    major = re.search(r"image:\s*postgres:(\d+)", resource_plane).group(1)
    assert major == "16"
    compose = text("database", "docker-compose.db.yml")
    images = re.findall(r"^\s*image:\s*(\S+)", compose, flags=re.MULTILINE)
    assert images == [f"postgres:{major}-alpine"]
    assert "latest" not in compose
    assert 'ports:\n      - "127.0.0.1:${DATABASE_LOCAL_PORT:-5432}:5432"' in compose, "loopback only"
    # The credentials and database are the db package's default DATABASE_URL.
    config = (TEMPLATE / "packages/db/src/config.ts").read_text(encoding="utf-8")
    assert 'DEFAULT_LOCAL_DATABASE_URL =\n  "postgres://postgres:postgres@localhost:5432/app"' in config
    for line in ("POSTGRES_USER: postgres", "POSTGRES_PASSWORD: postgres", "POSTGRES_DB: app"):
        assert line in compose


def test_the_drizzle_config_reads_the_connection_from_the_db_package():
    config = text("database", "apps/web/drizzle.config.ts")
    assert 'import { resolveDatabaseConfig } from "@repo/db";' in config
    assert 'dialect: "postgresql"' in config and 'schema: "./db/schema.ts"' in config and 'out: "./drizzle"' in config


# --- assert-prebuilt: .ts is allowed in payload/ and nowhere else ---------------------------------------------------


def pack(tmp_path: Path, files: list[str], name: str = "pkg.tgz") -> Path:
    path = tmp_path / name
    with tarfile.open(path, "w:gz") as bundle:
        for entry in ["package/package.json", "package/dist/index.js", "package/dist/index.d.ts", *files]:
            info = tarfile.TarInfo(entry)
            info.size = 0
            bundle.addfile(info, io.BytesIO(b""))
    return path


def assert_prebuilt(tarball: Path) -> subprocess.CompletedProcess:
    return subprocess.run(["node", str(ASSERT_PREBUILT), str(tarball)], capture_output=True, text=True)


needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


@needs_node
def test_assert_prebuilt_accepts_typescript_under_payload_only(tmp_path):
    result = assert_prebuilt(pack(tmp_path, ["package/payload/apps/web/drizzle.config.ts", "package/payload/Dockerfile"]))
    assert result.returncode == 0, result.stderr


@needs_node
@pytest.mark.parametrize("entry", [
    "package/dist/extra.ts", "package/dist/extra.tsx", "package/dist/extra.mts", "package/dist/extra.cts",
    "package/index.ts", "package/payloadx/config.ts", "package/migrations/payload/config.ts",
])
def test_assert_prebuilt_still_rejects_typescript_everywhere_else(tmp_path, entry):
    result = assert_prebuilt(pack(tmp_path, [entry]))
    assert result.returncode == 1
    assert f"TypeScript source in package: {entry}" in result.stderr


@needs_node
def test_assert_prebuilt_still_rejects_source_and_test_folders_and_paths_that_escape(tmp_path):
    result = assert_prebuilt(pack(tmp_path, ["package/src/index.js"]))
    assert result.returncode == 1 and "Development file in package: package/src/index.js" in result.stderr
    result = assert_prebuilt(pack(tmp_path, ["package/payload/../dist/evil.ts"], name="escape.tgz"))
    assert result.returncode == 1 and "Path escapes the package" in result.stderr and "TypeScript source" not in result.stderr.split("Path escapes")[0]


# --- sync with the real registry and the real payload folders ------------------------------------------------------------


def install_real_packages(project: Path, features: list[str]) -> None:
    dependencies = {}
    for feature_id in features:
        entry = FEATURES[feature_id]
        alias = "@repo/" + entry["package"].rsplit("/", 1)[-1]
        dependencies[alias] = f"https://example.invalid/{feature_id}.tgz"
        root = project / "node_modules" / alias
        root.mkdir(parents=True)
        (root / "package.json").write_text(json.dumps({"name": entry["package"], "version": entry["version"]}))
        shutil.copytree(payload_dir(feature_id), root / "payload")
    (project / "package.json").write_text(json.dumps({"name": "my-app", "dependencies": dependencies}))


def test_sync_copies_the_real_payload_files_and_check_then_passes(tmp_path, capsys):
    project = tmp_path / "my-app"
    project.mkdir()
    install_real_packages(project, ["web", "database", "object-storage"])
    registry = load_registry(TEMPLATE)
    assert sync_project(project, registry).applied
    for feature_id in WITH_PAYLOAD:
        for path in FEATURES[feature_id]["payload"]:
            assert (project / path).read_bytes() == (payload_dir(feature_id) / path).read_bytes()
    assert projects_main(["sync", "my-app", "--dir", str(project), "--check"]) == 0
    (project / "apps/web/drizzle.config.ts").write_text("// Factory-owned\nexport default {};\n")
    (project / "docker-compose.storage.yml").unlink()
    capsys.readouterr()
    assert projects_main(["sync", "my-app", "--dir", str(project), "--check"]) == 1
    out = capsys.readouterr().out
    assert "differs     apps/web/drizzle.config.ts (database)" in out and "missing     docker-compose.storage.yml (object-storage)" in out
