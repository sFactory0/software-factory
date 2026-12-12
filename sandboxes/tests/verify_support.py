"""Fakes for `projects verify` tests: a project checkout, a package manager, deploy-app, health and GitHub."""

from __future__ import annotations

import json
from pathlib import Path

from clean_room_support import tools as clean_room_tools
from projects_support import MemoryConfigStore, SHA, write_tree
from sandbox.app_deploy import AppDeployRequest, AppDeployResult
from sandbox.config_store import ConfigStoreError
from sandbox.projects._clean_room import CleanRoomTools
from sandbox.projects._gate import CommandResult
from sandbox.projects._github import RemoteProjectRevision
from sandbox.projects._health import await_health
from sandbox.projects._manifest import ProjectManifestStore
from sandbox.projects._receipts import InventoryReceiptStore
from sandbox.projects._registry import parse_registry
from sandbox.projects._verify import VerifyDeps

OWNER, REPO = "factory-org", "my-app"
NEW_SHA = "b" * 40
APP_URL = "https://my-app.apps.example.test"
TOKEN = "ghp_" + "x" * 30
MANIFEST_PATH = f"projects/{REPO}/features.yml"
DISTRIBUTION = {"type": "github-release", "repository": "factory-org/software-factory",
                "tagTemplate": "app-template/{name}/v{version}", "assetTemplate": "{name}-{version}.tgz"}
REGISTRY = parse_registry(json.dumps({
    "schemaVersion": 1,
    "distribution": DISTRIBUTION,
    "features": {
        "web": {"package": "@software-factory/web", "source": "packages/web", "version": "1.1.0", "requires": [],
                "payload": ["Dockerfile"], "libraries": []},
        "database": {"package": "@software-factory/db", "source": "packages/db", "version": "1.0.0",
                     "requires": ["web"], "payload": ["apps/web/drizzle.config.ts"], "libraries": ["pg"]},
        "object-storage": {"package": "@software-factory/storage", "source": "packages/storage", "version": "1.0.0",
                           "requires": ["web"], "payload": [], "libraries": ["@aws-sdk/client-s3"]},
        "mobile": {"package": None, "source": None, "version": "1.0.0", "requires": ["web"], "payload": [],
                   "libraries": [], "markers": ["apps/mobile/app.json", "apps/mobile/package.json"]},
    },
}))
PACKAGES = {"web": ("web", "Dockerfile", "FROM node:20\n"), "database": ("db", "apps/web/drizzle.config.ts", "export default {};\n"),
            "object-storage": ("storage", None, None)}


def release_url(feature: str, version: str) -> str:
    return REGISTRY.tarball_url(feature, version) or ""


def project_files(*, features: tuple[str, ...] = ("web", "database"), versions: dict[str, str] | None = None,
                  scripts: dict[str, str] | None = None, lockfile: str = "pnpm-lock.yaml",
                  specs: dict[str, str] | None = None, drift: tuple[str, ...] = (), docker_files: bool = True) -> dict[str, str]:
    """A project's committed files: package.json with factory URL dependencies, a lockfile and synced payload files.

    With `docker_files`, a project with the `web` feature also has the Portable Core's compose file, and one with the
    `database` feature the local database's, and an `.env.example` the way the scaffolder writes it.
    """
    versions = versions or {}
    dependencies = {"next": "16.3.4"}
    files: dict[str, str] = {lockfile: "lockfileVersion: '9.0'\n"}
    for feature in features:
        name, payload_path, body = PACKAGES[feature]
        version = versions.get(feature, REGISTRY.features[feature].version)
        dependencies[f"@repo/{name}"] = (specs or {}).get(feature, release_url(feature, version))
        if payload_path:
            files[payload_path] = ("drifted\n" if feature in drift else body)
    if docker_files and "web" in features:
        files["docker-compose.yml"] = "services:\n  web:\n    env_file: .env\n"
        files[".env.example"] = "NEXT_PUBLIC_APP_URL=http://localhost:3000\nBETTER_AUTH_SECRET=replace-with-32-char-random-secret\n"
        if "database" in features:
            files["docker-compose.db.yml"] = "services:\n  database:\n    image: postgres:16-alpine\n"
            files[".env.example"] += "DATABASE_URL=postgres://postgres:postgres@localhost:5432/app\n"
    files["package.json"] = json.dumps({
        "name": "my-app", "dependencies": dependencies,
        "scripts": scripts if scripts is not None else {"typecheck": "tsc", "build": "next build", "test": "vitest run"},
    })
    return files


def install_tree(root: Path, *, features: tuple[str, ...] = ("web", "database"), versions: dict[str, str] | None = None) -> None:
    """What `pnpm install` leaves in node_modules: each package's package.json and payload folder."""
    versions = versions or {}
    for feature in features:
        name, payload_path, body = PACKAGES[feature]
        manifest = json.dumps({"name": f"@software-factory/{name}", "version": versions.get(feature, REGISTRY.features[feature].version)})
        write_tree(root / "node_modules" / "@repo" / name,
                   {"package.json": manifest, **({f"payload/{payload_path}": body} if payload_path else {})})


class FakeProject:
    """The fake `fetch`: writes the committed files, and records what commit it was asked for."""

    def __init__(self, files: dict[str, str]):
        self.files, self.fetched = files, []

    def __call__(self, commit: str, destination: Path) -> None:
        self.fetched.append(commit)
        write_tree(destination, self.files)


class FakeRunner:
    """Stands in for the package manager. `install` populates node_modules like the real one."""

    def __init__(self, *, features: tuple[str, ...] = ("web", "database"), versions: dict[str, str] | None = None,
                 results: dict[str, CommandResult] | None = None, version: str = "12.25.1"):
        self.features, self.versions, self.results, self.version = features, versions, results or {}, version
        self.calls: list[tuple[tuple[str, ...], Path, dict[str, str]]] = []

    def __call__(self, argv, cwd, env):
        self.calls.append((tuple(argv), Path(cwd), dict(env)))
        command = " ".join(argv)
        if command in self.results:
            return self.results[command]
        if command.endswith("--version"):
            return CommandResult(0, self.version + "\n")
        if command in ("pnpm install --frozen-lockfile", "npm ci"):
            install_tree(Path(cwd), features=self.features, versions=self.versions)
        return CommandResult(0, "ok")

    @property
    def commands(self) -> list[str]:
        return [" ".join(call[0]) for call in self.calls]


class FakeHead:
    """`get_default_branch_revision`: answers one revision per call, repeating the last."""

    def __init__(self, *revisions: RemoteProjectRevision):
        self.revisions = list(revisions) or [RemoteProjectRevision("main", SHA)]
        self.calls = 0

    def __call__(self) -> RemoteProjectRevision:
        revision = self.revisions[min(self.calls, len(self.revisions) - 1)]
        self.calls += 1
        return revision


class FakeDeploy:
    def __init__(self, error: Exception | None = None, on_deploy=None, commit: str | None = None):
        self.requests: list[AppDeployRequest] = []
        self.error, self.on_deploy, self.commit = error, on_deploy, commit

    def __call__(self, request: AppDeployRequest) -> AppDeployResult:
        self.requests.append(request)
        if self.on_deploy:
            self.on_deploy()
        if self.error:
            raise self.error
        return AppDeployResult(REPO, REPO, f"/root/{REPO}", "my-app.apps.example.test", APP_URL, f"{REPO}-web",
                               "github", False, commit=self.commit)


class FakeHealth:
    """The health request: bodies (or errors) are consumed one per attempt; the real evaluation and retry run."""

    def __init__(self, *answers: dict | Exception):
        self.answers = list(answers) or [{"status": "ok", "checks": {"database": "ok", "storage": "ok"}}]
        self.urls: list[str] = []
        self.sleeps: list[float] = []

    def fetch(self, url: str) -> dict:
        self.urls.append(url)
        answer = self.answers[min(len(self.urls) - 1, len(self.answers) - 1)]
        if isinstance(answer, Exception):
            raise answer
        return answer

    def __call__(self, url, required):
        return await_health(url, required, fetch=self.fetch, sleep=self.sleeps.append)


class FailingStore(MemoryConfigStore):
    """A config store whose writes fail the way an outage does."""

    def __init__(self, *, fail_writes: bool | Exception = False):
        super().__init__()
        self.fail_writes = fail_writes

    def write(self, path, content, message, *, expected_sha=None):
        if self.fail_writes:
            raise self.fail_writes if isinstance(self.fail_writes, Exception) else ConfigStoreError("config store unreachable")
        return super().write(path, content, message, expected_sha=expected_sha)


class Harness:
    """One verify run's fakes, with a connected project, and helpers to read what happened."""

    def __init__(self, tmp_path: Path, *, files: dict[str, str] | None = None, runner: FakeRunner | None = None,
                 head: FakeHead | None = None, deploy: FakeDeploy | None = None, health: FakeHealth | None = None,
                 preflight=lambda: None, existing: dict | None = None, store: FailingStore | None = None,
                 clean_room: CleanRoomTools | None = None):
        self.store = store or FailingStore()
        self.manifests = ProjectManifestStore(self.store)
        self.manifests.register(REPO)
        for feature_id, entry in (existing or {}).items():
            self.manifests.set_feature(REPO, feature_id, entry)
        self.project = FakeProject(files or project_files())
        self.runner = runner or FakeRunner()
        self.head = head or FakeHead()
        self.deploy = deploy or FakeDeploy()
        self.health = health or FakeHealth()
        self.clean_room = clean_room or clean_room_tools()
        self.receipts = InventoryReceiptStore(tmp_path / "retry")
        self.said: list[str] = []
        self.deps = VerifyDeps(
            preflight=preflight, head=self.head, fetch=self.project, run=self.runner, registry=REGISTRY,
            manifests=self.manifests, deploy=self.deploy, health=self.health, receipts=self.receipts,
            say=self.said.append, secrets=(TOKEN,),
        )
        self.before = self.manifest_bytes()
        self.writes_before = len(self.store.writes)

    def manifest_bytes(self) -> bytes:
        return self.store.files[MANIFEST_PATH].content

    def manifest_unchanged(self) -> bool:
        return self.manifest_bytes() == self.before and len(self.store.writes) == self.writes_before

    def recorded(self) -> dict:
        return self.manifests.read(REPO)[1].features

