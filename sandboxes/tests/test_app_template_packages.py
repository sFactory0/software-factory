"""Feature registry (app-template/features.json), package manifests and release workflow.

Spec: ADR 0135 (feature ids), ADR 0137 (prebuilt packages), ADR 0141 (release tarballs, pnpm 12).
"""

from __future__ import annotations

import json
import re
import shutil
import tempfile
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
TEMPLATE = REPO / "app-template"
REGISTRY = json.loads((TEMPLATE / "features.json").read_text(encoding="utf-8"))
FEATURES: dict[str, dict] = REGISTRY["features"]
WORKFLOWS = REPO / ".github" / "workflows"

FEATURE_IDS = {"web", "styling", "auth", "database", "mobile", "agent-skills", "object-storage"}
SEMVER = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")
PACKAGE_NAME = re.compile(r"^@[a-z0-9][a-z0-9-]*/[a-z][a-z0-9-]*$")
ENTRY_KEYS = {"package", "source", "version", "requires", "payload", "libraries"}
OPTIONAL_ENTRY_KEYS = {"payloadIntroducedIn", "markers"}


def test_registry_lists_exactly_the_feature_ids_of_adr_0135():
    assert REGISTRY["schemaVersion"] == 1
    assert set(REGISTRY) == {"$comment", "schemaVersion", "distribution", "features"}
    assert set(FEATURES) == FEATURE_IDS


@pytest.mark.parametrize("feature_id", sorted(FEATURES))
def test_entry_schema(feature_id):
    entry = FEATURES[feature_id]
    assert set(entry) == ENTRY_KEYS | (OPTIONAL_ENTRY_KEYS & set(entry))
    assert SEMVER.match(entry["version"])
    # Every feature started at 1.0.0 (ADR 0139). `db` is at 1.2.0: 1.1.0 added the migration check (#246) and 1.2.0 derives the local compose name (#266); `object-storage` is at 1.1.0 for the same fix.
    # `web` is at 1.1.0: its compose file is portable and the Host Overlay carries what only the Factory Host needs (ADR 0144).
    # `web` is at 1.3.0: it adds the CI image workflow and runs migrations from the runner image.
    # `auth` is at 1.1.0: an opt-in `SIGNUP_OPEN=true` lets any email sign up; the default stays closed.
    assert entry["version"] == {"database": "1.2.0", "object-storage": "1.1.0", "web": "1.3.0", "auth": "1.1.0"}.get(feature_id, "1.0.0")

    if entry["package"] is None:
        assert entry["source"] is None, "a feature without a package has no source directory"
        assert entry["markers"], "a feature without a package needs presence markers"
    else:
        assert PACKAGE_NAME.match(entry["package"])
        assert re.fullmatch(r"packages/[a-z][a-z0-9-]*", entry["source"])

    for key in ("requires", "payload", "libraries", "markers"):
        assert isinstance(entry.get(key, []), list)
        assert all(isinstance(item, str) and item for item in entry.get(key, []))
        assert len(entry.get(key, [])) == len(set(entry.get(key, []))), f"{key} has duplicates"

    for path in entry.get("markers", []):
        parts = Path(path).parts
        assert not Path(path).is_absolute() and ".." not in parts, f"marker path must stay inside the project: {path}"

    introduced = entry.get("payloadIntroducedIn", {})
    assert isinstance(introduced, dict)
    assert set(introduced) <= set(entry["payload"]), "payloadIntroducedIn names a file the feature does not ship"
    for path, version in introduced.items():
        assert SEMVER.match(version), f"{path} has a non-semver introduced version"
        assert tuple(int(part) for part in version.split(".")) <= tuple(int(part) for part in entry["version"].split(".")), (
            f"{path} claims to appear after the registry version"
        )

    for path in entry["payload"]:
        parts = Path(path).parts
        assert not Path(path).is_absolute() and ".." not in parts, f"payload path must stay inside the project: {path}"


def test_package_names_and_sources_are_unique():
    packages = [e["package"] for e in FEATURES.values() if e["package"]]
    sources = [e["source"] for e in FEATURES.values() if e["source"]]
    assert len(packages) == len(set(packages))
    assert len(sources) == len(set(sources))
    assert len({name.split("/")[0] for name in packages}) == 1, "one npm scope for all packages"


def test_dependencies_resolve_and_are_acyclic():
    for feature_id, entry in FEATURES.items():
        assert feature_id not in entry["requires"]
        unknown = set(entry["requires"]) - set(FEATURES)
        assert not unknown, f"{feature_id} requires unknown features {unknown}"

    visiting: set[str] = set()
    done: set[str] = set()

    def visit(node: str) -> None:
        assert node not in visiting, f"dependency cycle through {node}"
        if node in done:
            return
        visiting.add(node)
        for dep in FEATURES[node]["requires"]:
            visit(dep)
        visiting.discard(node)
        done.add(node)

    for feature_id in FEATURES:
        visit(feature_id)


def test_contract_dependencies_of_adr_0135_and_0139():
    assert FEATURES["web"]["requires"] == []
    for feature_id in ("styling", "database", "mobile"):
        assert "web" in FEATURES[feature_id]["requires"]
    assert {"web", "database"} <= set(FEATURES["auth"]["requires"])


def _built_packages() -> list[tuple[str, dict]]:
    return [(fid, e) for fid, e in sorted(FEATURES.items()) if e["source"] and (TEMPLATE / e["source"] / "package.json").exists()]


def test_the_packages_of_this_slice_exist():
    assert {fid for fid, _ in _built_packages()} >= {"web", "database", "object-storage"}


@pytest.mark.parametrize("feature_id,entry", _built_packages())
def test_package_manifest_matches_registry_and_ships_prebuilt_output(feature_id, entry):
    manifest = json.loads((TEMPLATE / entry["source"] / "package.json").read_text(encoding="utf-8"))
    assert manifest["name"] == entry["package"]
    assert manifest["version"] == entry["version"]
    assert not manifest.get("private"), "a published package cannot be private"
    assert manifest["type"] == "module"
    assert manifest["files"] and "src" not in manifest["files"]
    assert "dist" in manifest["files"]
    assert manifest["scripts"]["prepack"], "prepack builds so a tarball is never stale"

    declared = json.dumps({k: manifest.get(k) for k in ("main", "types", "exports")})
    assert ".ts\"" not in declared.replace(".d.ts\"", ""), "entry points must be compiled output, not .ts source"
    assert "./src/" not in declared
    assert "./dist/" in declared

    config = json.loads((TEMPLATE / entry["source"] / "tsconfig.build.json").read_text(encoding="utf-8"))
    own = json.loads((TEMPLATE / entry["source"] / "tsconfig.json").read_text(encoding="utf-8"))
    assert own["compilerOptions"]["module"] == "NodeNext"
    assert own["compilerOptions"]["moduleResolution"] == "NodeNext"
    assert own["compilerOptions"]["declaration"] is True
    assert config["compilerOptions"]["outDir"] == "dist"


@pytest.mark.parametrize("feature_id,entry", _built_packages())
def test_package_source_uses_explicit_js_specifiers(feature_id, entry):
    relative_import = re.compile(r"""from\s+["'](\.{1,2}/[^"']+)["']""")
    for source in (TEMPLATE / entry["source"] / "src").rglob("*.ts"):
        for specifier in relative_import.findall(source.read_text(encoding="utf-8")):
            assert specifier.endswith(".js"), f"{source.relative_to(REPO)}: {specifier} needs an explicit .js specifier"


def test_object_storage_payload_is_shipped_and_pins_its_image():
    entry = FEATURES["object-storage"]
    package = TEMPLATE / entry["source"]
    manifest = json.loads((package / "package.json").read_text(encoding="utf-8"))
    assert "payload" in manifest["files"], "the payload folder must be in the tarball"
    assert entry["payload"], "the registry lists the files the sync command copies in"
    for path in entry["payload"]:
        assert (package / "payload" / path).is_file(), f"registry payload {path} is missing from payload/"
    compose = (package / "payload" / "docker-compose.storage.yml").read_text(encoding="utf-8")
    images = re.findall(r"^\s*image:\s*(\S+)", compose, flags=re.MULTILINE)
    assert images and all(re.fullmatch(r"[\w./-]+:\d+(\.\d+)*", image) for image in images), "pin an image tag, not latest"
    assert "latest" not in compose


# --- distribution (ADR 0141) ---------------------------------------------------------------

DISTRIBUTION: dict = REGISTRY["distribution"]
REPOSITORY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9._-]+$")


def _fill(template: str, name: str, version: str) -> str:
    return template.replace("{name}", name).replace("{version}", version)


def tarball_url(feature_id: str) -> str:
    """The URL a project's package.json uses for a feature's package (ADR 0141, decision 3)."""
    entry = FEATURES[feature_id]
    assert entry["source"], f"{feature_id} has no package"
    name = Path(entry["source"]).name
    tag = _fill(DISTRIBUTION["tagTemplate"], name, entry["version"])
    asset = _fill(DISTRIBUTION["assetTemplate"], name, entry["version"])
    return f"https://github.com/{DISTRIBUTION['repository']}/releases/download/{tag}/{asset}"


def test_distribution_block_is_a_github_release_of_this_repository():
    assert set(DISTRIBUTION) == {"type", "repository", "tagTemplate", "assetTemplate"}
    assert DISTRIBUTION["type"] == "github-release"
    assert REPOSITORY.match(DISTRIBUTION["repository"])
    assert DISTRIBUTION["repository"] == "sFactory0/software-factory"
    for key in ("tagTemplate", "assetTemplate"):
        template = DISTRIBUTION[key]
        assert "{name}" in template and "{version}" in template, f"{key} must name the package and the version"
        assert not re.sub(r"\{(name|version)\}", "", template).count("{"), f"{key} has an unknown placeholder"
        assert not re.search(r"\s", template)
    assert DISTRIBUTION["assetTemplate"].endswith(".tgz")
    assert "/" not in DISTRIBUTION["assetTemplate"]


def test_no_registry_is_configured_for_the_packages():
    """ADR 0141: no registry, no token. Package names stay @software-factory/<name>."""
    assert "registry" not in REGISTRY
    assert {e["package"].split("/")[0] for e in FEATURES.values() if e["package"]} == {"@software-factory"}
    for path in [REPO / ".npmrc", TEMPLATE / ".npmrc", *TEMPLATE.glob("packages/*/.npmrc")]:
        assert not path.exists(), f"{path.relative_to(REPO)}: no .npmrc, installs are anonymous"


def test_every_package_feature_has_a_computed_tarball_url():
    urls = {fid: tarball_url(fid) for fid, e in FEATURES.items() if e["package"]}
    assert set(urls) == {"web", "styling", "auth", "database", "object-storage"}
    assert urls["web"] == "https://github.com/sFactory0/software-factory/releases/download/app-template/web/v1.3.0/web-1.3.0.tgz"
    # The asset and the tag are named after the package directory, not the feature id.
    assert urls["database"].endswith("/app-template/db/v1.2.0/db-1.2.0.tgz")
    assert urls["object-storage"].endswith("/app-template/storage/v1.1.0/storage-1.1.0.tgz")
    assert len(set(urls.values())) == len(urls)
    for url in urls.values():
        assert re.fullmatch(r"https://github\.com/[\w.-]+/[\w.-]+/releases/download/[\w./-]+/[\w.-]+\.tgz", url), url


@pytest.mark.parametrize("feature_id,entry", [(fid, e) for fid, e in sorted(FEATURES.items()) if e["package"] is None])
def test_features_without_a_package_have_no_tarball_url(feature_id, entry):
    with pytest.raises(AssertionError):
        tarball_url(feature_id)


# --- pnpm 12 (ADR 0141, decision 4) ------------------------------------------------------------

PNPM = "12.25.1"


def test_the_template_pins_one_pnpm_version_everywhere():
    # base/package.json holds create-app placeholders, so it is not valid JSON yet.
    assert f'"packageManager": "pnpm@{PNPM}"' in (TEMPLATE / "base" / "package.json").read_text(encoding="utf-8")
    dockerfiles = [TEMPLATE / "packages/web/payload/Dockerfile", TEMPLATE / "integration/fixtures/consumer/Dockerfile"]
    for dockerfile in dockerfiles:
        text = dockerfile.read_text(encoding="utf-8")
        assert f"corepack prepare pnpm@{PNPM} --activate" in text, dockerfile
    # The sandbox image activates the same pnpm, so a sandbox can reinstall the factory's URL tarballs (`create-app`,
    # `projects verify`'s gate) without a download. Repos that pin their own `packageManager` keep it through corepack.
    # The sandbox image builds its `corepack prepare` command from the pnpm pin in shared/image/manifest.yaml.
    image_manifest = yaml.safe_load((REPO / "sandboxes/shared/image/manifest.yaml").read_text(encoding="utf-8"))
    assert image_manifest["versions"]["pnpm"] == PNPM
    for workflow in sorted(WORKFLOWS.glob("app-template-*.yml")):
        text = workflow.read_text(encoding="utf-8")
        versions = re.findall(r"npm install --global pnpm@(\S+)", text)
        assert versions and set(versions) == {PNPM}, f"{workflow.name}: {versions}"
        assert "pnpm/action-setup" not in text, "it refuses a version that differs from the root packageManager"
    # Nothing in the template still names the version that cannot reinstall a URL tarball from its lockfile.
    for path in TEMPLATE.rglob("*"):
        if path.is_file() and "node_modules" not in path.parts and path.suffix in {".json", ".yml", ".yaml", ".md", ".ts", ".mjs", ""}:
            assert "10.31.0" not in path.read_text(encoding="utf-8", errors="ignore"), path.relative_to(REPO)


def test_template_dockerfiles_use_the_sandbox_node_major():
    """The sandbox manifest is the single Node major pin for template images too."""
    image_manifest = yaml.safe_load((REPO / "sandboxes/shared/image/manifest.yaml").read_text(encoding="utf-8"))
    node_major = image_manifest["versions"]["node_major"]
    dockerfiles = [TEMPLATE / "packages/web/payload/Dockerfile", TEMPLATE / "integration/fixtures/consumer/Dockerfile"]
    for dockerfile in dockerfiles:
        text = dockerfile.read_text(encoding="utf-8")
        majors = re.findall(r"^FROM node:(\d+)-alpine(?:\s|$)", text, re.MULTILINE)
        assert majors and set(majors) == {str(node_major)}, f"{dockerfile.relative_to(REPO)}: Node majors {majors}, expected {node_major}"


def test_template_node_sync_rewrites_only_the_two_template_dockerfiles():
    """Changing the manifest pin is applied by the documented sync command."""
    from sandbox.template_node import DOCKERFILES, sync_template_node

    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary)
        manifest = (REPO / "sandboxes/shared/image/manifest.yaml").read_text(encoding="utf-8")
        (root / "sandboxes/shared/image").mkdir(parents=True)
        modified_manifest, replacements = re.subn(r"(?m)^  node_major: \d+$", "  node_major: 26", manifest)
        assert replacements == 1
        (root / "sandboxes/shared/image/manifest.yaml").write_text(modified_manifest, encoding="utf-8")
        for relative in DOCKERFILES:
            destination = root / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(REPO / relative, destination)

        changed = sync_template_node(root)
        assert set(path.relative_to(root) for path in changed) == set(DOCKERFILES)
        for relative in DOCKERFILES:
            text = (root / relative).read_text(encoding="utf-8")
            assert re.findall(r"^FROM node:(\d+)-alpine(?:\s|$)", text, re.MULTILINE) == ["26"] * text.count("FROM node:")


def test_web_auth_client_uses_same_origin_and_image_build_has_no_public_urls():
    """The browser client must not bake an environment hostname into the web image."""
    auth_client = (TEMPLATE / "apps/web/glue-auth/lib/auth-client.ts").read_text(encoding="utf-8")
    assert "NEXT_PUBLIC_APP_URL" not in auth_client
    assert not re.search(r"https?://", auth_client), "browser auth client must use the page origin"
    dockerfile = (TEMPLATE / "packages/web/payload/Dockerfile").read_text(encoding="utf-8")
    compose = (TEMPLATE / "packages/web/payload/docker-compose.yml").read_text(encoding="utf-8")
    for value in ("NEXT_PUBLIC_APP_URL", "EXPO_PUBLIC_API_URL"):
        assert value not in dockerfile, f"web Dockerfile still accepts {value} at build time"
        assert value not in compose, f"web Compose still passes {value} as a build argument"


def test_template_projects_decide_dependency_build_scripts_in_pnpm_workspace_yaml():
    """pnpm 12 reads build-script decisions from pnpm-workspace.yaml; undecided scripts are skipped."""
    projects = [*(TEMPLATE / "packages").glob("*/package.json"), TEMPLATE / "integration/fixtures/consumer/package.json", TEMPLATE / "base/package.json"]
    for manifest in projects:
        assert not re.search(r'"pnpm"\s*:', manifest.read_text(encoding="utf-8")), f"{manifest.relative_to(REPO)}: use pnpm-workspace.yaml"
    for directory in (TEMPLATE / "packages/web/payload", TEMPLATE / "integration/fixtures/consumer", TEMPLATE / "packages/db", TEMPLATE / "packages/auth"):
        config = yaml.safe_load((directory / "pnpm-workspace.yaml").read_text(encoding="utf-8"))
        assert isinstance(config["allowBuilds"], dict) and config["allowBuilds"]
        assert "onlyBuiltDependencies" not in config and "ignoredBuiltDependencies" not in config


def test_template_lockfiles_were_written_by_pnpm_12():
    lockfiles = sorted(TEMPLATE.glob("packages/*/pnpm-lock.yaml")) + [TEMPLATE / "integration/pnpm-lock.yaml"]
    assert len(lockfiles) == 6
    for lockfile in lockfiles:
        text = lockfile.read_text(encoding="utf-8")
        assert text.startswith("lockfileVersion: '9.0'")
        assert "vite@8.4.1" not in text, f"{lockfile.relative_to(REPO)}: published inside pnpm 12's default minimumReleaseAge"


def test_installs_in_the_template_do_not_ignore_the_workspace_file():
    """`--ignore-workspace` makes pnpm 12 skip pnpm-workspace.yaml, where the build-script decisions live."""
    for path in [*WORKFLOWS.glob("app-template-*.yml"), *(TEMPLATE / "integration").rglob("*.ts"), *(TEMPLATE / "integration").rglob("Dockerfile")]:
        if "node_modules" not in path.parts:
            assert "--ignore-workspace" not in path.read_text(encoding="utf-8"), path.relative_to(REPO)


# --- release workflow (ADR 0141, decisions 1, 5 and 6) -----------------------------------------


def _release() -> tuple[dict, str]:
    text = (WORKFLOWS / "app-template-release.yml").read_text(encoding="utf-8")
    return yaml.safe_load(text), text


def _code(text: str) -> str:
    """The workflow text without its comment lines."""
    return "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))


def _runs(job: dict) -> str:
    return "\n".join(step.get("run", "") for step in job["steps"])


def _uses(job: dict) -> list[str]:
    return [step["uses"] for step in job["steps"] if "uses" in step]


def test_release_workflow_is_manual_dispatch_only_with_a_tag_input():
    workflow, text = _release()
    triggers = workflow.get(True) or workflow.get("on")
    assert set(triggers) == {"workflow_dispatch"}, "manual dispatch only: no tag, branch, or PR trigger can release"
    inputs = triggers["workflow_dispatch"]["inputs"]
    assert set(inputs) == {"tag"}
    assert inputs["tag"]["required"] is True
    assert "inputs.tag" in text and "github.ref_name" not in text
    # The distribution block still computes the tag the operator must supply.
    tag = _fill(DISTRIBUTION["tagTemplate"], "web", "1.2.3")
    assert tag.startswith("app-template/web/v")


def test_release_workflow_has_a_build_job_and_a_release_job_only():
    workflow, _ = _release()
    assert set(workflow["jobs"]) == {"build", "release"}
    assert workflow["permissions"] == {"contents": "read"}


def test_the_build_job_is_read_only():
    workflow, _ = _release()
    build = workflow["jobs"]["build"]
    assert build["permissions"] == {"contents": "read"}
    assert "needs" not in build and "if" not in build
    assert not any(action.startswith(("actions/attest", "softprops/")) for action in _uses(build))
    assert "gh release" not in _runs(build)


def test_the_release_job_is_gated_on_the_publish_variable_and_is_the_only_writer():
    workflow, text = _release()
    release = workflow["jobs"]["release"]
    assert release["needs"] == "build"
    assert str(release["if"]).replace("${{", "").replace("}}", "").strip() == "vars.APP_TEMPLATE_PUBLISH == 'true'"
    assert release["permissions"] == {"contents": "write", "id-token": "write", "attestations": "write"}
    writers = [name for name, job in workflow["jobs"].items() if "write" in job.get("permissions", {}).values()]
    assert writers == ["release"]
    # The variable is read, never set to true, anywhere in this repository's workflows.
    for path in WORKFLOWS.glob("*.yml"):
        assert not re.search(r"APP_TEMPLATE_PUBLISH\s*[:=]\s*[\"']?true", path.read_text(encoding="utf-8")), path.name
    assert _code(text).count("APP_TEMPLATE_PUBLISH") == 1


def test_the_release_job_attests_then_creates_the_release_with_the_tarball():
    workflow, _ = _release()
    release = workflow["jobs"]["release"]
    attest = [i for i, step in enumerate(release["steps"]) if step.get("uses", "").startswith("actions/attest-build-provenance@")]
    create = [i for i, step in enumerate(release["steps"]) if "gh release create" in step.get("run", "")]
    assert len(attest) == 1 and len(create) == 1 and attest[0] < create[0]
    assert "download-artifact" in "".join(_uses(release))
    assert "needs.build.outputs.asset" in release["steps"][attest[0]]["with"]["subject-path"]
    script = release["steps"][create[0]]["run"]
    assert '"$RUNNER_TEMP/tarball/$ASSET"' in script and "--verify-tag" in script
    # It stops if a release for the tag exists, before creating anything.
    assert script.index("gh release view") < script.index("gh release create")
    assert "already exists" in script


def test_release_workflow_never_overwrites_a_release_or_an_asset():
    _, text = _release()
    code = _code(text)
    for forbidden in ("--clobber", "gh release upload", "gh release edit", "gh release delete", "gh release delete-asset", "--force", "overwrite"):
        assert forbidden not in code, forbidden
    assert code.count("gh release create") == 1


def test_release_workflow_has_no_registry_publish():
    _, text = _release()
    code = _code(text)
    for forbidden in ("npm publish", "pnpm publish", "NPM_TOKEN", "NODE_AUTH_TOKEN", "--provenance", "registry-url", "registry.npmjs.org", "npm.pkg.github.com", "--access public"):
        assert forbidden not in code, forbidden
    assert "APP_TEMPLATE_NPM_PUBLISH" not in text


def test_release_workflow_builds_tests_and_asserts_prebuilt_before_the_artifact_is_kept():
    workflow, _ = _release()
    build = workflow["jobs"]["build"]
    joined = _runs(build)
    markers = ("--frozen-lockfile", "typecheck", "pnpm test", "pnpm pack", "assert-prebuilt")
    order = [joined.index(marker) for marker in markers]
    assert order == sorted(order)
    upload = [i for i, step in enumerate(build["steps"]) if step.get("uses", "").startswith("actions/upload-artifact@")]
    assert len(upload) == 1
    assert build["steps"][upload[0]]["with"]["if-no-files-found"] == "error"
    assert max(i for i, step in enumerate(build["steps"]) if "assert-prebuilt" in step.get("run", "")) < upload[0]
    # Tag, package.json and features.json versions must agree, and the tag must be the one features.json computes.
    resolve = joined[: joined.index("--frozen-lockfile")]
    assert "Version mismatch" in resolve and "features.json computes" in resolve
    assert "distribution" in resolve and "tagTemplate" in resolve and "assetTemplate" in resolve


def test_release_workflow_renames_the_tarball_to_the_computed_asset_name():
    workflow, _ = _release()
    pack = next(step for step in workflow["jobs"]["build"]["steps"] if step.get("id") == "pack")
    assert pack["env"]["ASSET"] == "${{ steps.tag.outputs.asset }}"
    assert '"$RUNNER_TEMP/pack/$ASSET"' in pack["run"] and "sha256sum" in pack["run"]
    # The release job checks the downloaded file against the hash the build job computed.
    release = workflow["jobs"]["release"]
    check = next(step for step in release["steps"] if "sha256sum --check" in step.get("run", ""))
    assert check["env"]["EXPECTED_SHA256"] == "${{ needs.build.outputs.sha256 }}"
