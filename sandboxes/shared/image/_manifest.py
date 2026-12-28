"""The typed schema and loader for `shared/image/manifest.yaml` (ADR 0162).

The manifest is the one authority for the Shared Base Image and its optional
layers. `_base.py` and `_sandbox.py` interpret it; `_tools.py` and
`_versions.py` expose its rows through the public `shared.image` names.
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from shared.yaml_loader import load_yaml_file

from ._paths import _SCRIPTS_SEARCH_DIRS, REPO_ROOT, _resolve_file

MANIFEST_PATH = Path(__file__).with_name("manifest.yaml")


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Versions(StrictModel):
    node_major: int
    node_version: str
    node_sha256: str
    node_size_bytes: int
    pnpm: str
    ruff: str
    sops: str
    sops_sha256: str
    yq: str
    gh_version: str
    gh_sha256: str
    t3_version: str
    t3_sha256: str
    codex_version: str
    claude_code_version: str
    opencode_version: str
    opencode_sha512: str
    antigravity_version: str
    antigravity_build: str
    antigravity_sha512: str
    antigravity_bytes: int
    playwright_version: str
    # Pinned release assets: each digest is the publisher's own checksum or release metadata (ADR 0039).
    cloudflared_version: str
    cloudflared_sha256: str
    yq_sha256: str
    uv_version: str
    uv_sha256: str
    ruff_wheel_sha256: str
    android_cmdline_tools_sha1: str
    android_platform_tools_version: str
    android_platform_tools_sha1: str
    android_platforms_34_sha1: str
    android_build_tools_34_sha1: str
    android_cmake_version: str
    android_cmake_sha1: str
    android_ndk_version: str
    android_ndk_sha1: str
    chrome_version: str
    chrome_sha256: str
    pnpm_sha512: str
    modal_wheel_sha256: str
    ngrok_version: str
    ngrok_sha512: str
    codex_sha512: str
    claude_code_sha512: str
    vercel_version: str
    vercel_sha512: str

    @model_validator(mode="after")
    def node_major_matches_version(self):
        if not self.node_version.startswith(f"{self.node_major}."):
            raise ValueError(
                f"node_version {self.node_version!r} does not match node_major {self.node_major}"
            )
        return self


class ImageSpec(StrictModel):
    registry: str
    python: str


class RunStep(StrictModel):
    kind: Literal["run"]
    command: str


class TemplateStep(StrictModel):
    kind: Literal["template"]
    command: str


class NodeStep(StrictModel):
    """The official Node.js linux-x64 release named by the `versions` entries `node_version`, `node_sha256`
    and `node_size_bytes`, verified before it is extracted into `/usr` so `/usr/bin/node` and the npm
    prefix `/usr` match the OpenShell policy."""

    kind: Literal["node"]
    major: str


class DownloadStep(StrictModel):
    """A file fetched from an official URL and verified against a digest before the file is used.

    `sha256`, `sha512` and `sha1` each name a `versions` entry that holds the expected digest; exactly one is
    required. A `sha1` digest is the publisher's index value and needs `size_bytes`, which is checked too.
    """

    kind: Literal["download"]
    repo: str | None = None
    version: str | None = None
    asset: str | None = None
    url: str | None = None
    destination: str
    chmod: bool = False
    sha256: str | None = None
    sha512: str | None = None
    sha1: str | None = None
    size_bytes: int | None = None

    @model_validator(mode="after")
    def exactly_one_source(self):
        if bool(self.url) == bool(self.repo):
            raise ValueError("download needs exactly one of url or repo")
        if self.repo and not (self.version and self.asset):
            raise ValueError("a repo download needs version and asset")
        digests = [name for name in ("sha256", "sha512", "sha1") if getattr(self, name)]
        if len(digests) != 1:
            raise ValueError("download needs exactly one of sha256, sha512 or sha1")
        if self.sha1 and self.size_bytes is None:
            raise ValueError("a sha1 download also needs size_bytes")
        return self


class NpmPackage(StrictModel):
    name: str
    version: str | None = None


class NpmGlobalStep(StrictModel):
    kind: Literal["npm_global"]
    packages: tuple[NpmPackage, ...]
    ignore_scripts: bool = False


class UvToolStep(StrictModel):
    """Installs a tool from a local wheel that an earlier download step verified."""

    kind: Literal["uv_tool"]
    name: str
    wheel: str
    python: str = "python3"


class SymlinkStep(StrictModel):
    kind: Literal["symlink"]
    target: str
    link: str


class PythonConstantStep(StrictModel):
    kind: Literal["python_constant"]
    name: str


InstallStep = Annotated[
    RunStep
    | TemplateStep
    | NodeStep
    | DownloadStep
    | NpmGlobalStep
    | UvToolStep
    | SymlinkStep
    | PythonConstantStep,
    Field(discriminator="kind"),
]


def _source_path(value: str | Path) -> Path:
    """Resolves a manifest path the way the old image modules resolved files."""
    text = str(value)
    candidate = REPO_ROOT / text
    if candidate.exists():
        return candidate
    return _resolve_file(Path(text).name, *_SCRIPTS_SEARCH_DIRS)


class SourceModel(StrictModel):
    source: Path

    @field_validator("source", mode="before")
    @classmethod
    def resolve_source(cls, value: str | Path) -> Path:
        return _source_path(value)


class ToolSpec(SourceModel):
    name: str
    install: str
    chmod: Literal["group", "group_last", "after_links"] | None = None
    in_scripts_dir: bool = False
    bin_aliases: tuple[str, ...] = ()
    scripts_aliases: tuple[str, ...] = ()
    refresh_on_restore: bool = False


class DirectorySpec(SourceModel):
    install: str
    copy_files: bool = True


class LinkSpec(StrictModel):
    target: str
    link: str


class SkillsSpec(SourceModel):
    install: str
    prepare: str
    links: tuple[LinkSpec, ...] = ()


class FileSpec(SourceModel):
    name: str
    install: str
    if_present: bool = True


class BaseSpec(StrictModel):
    image: ImageSpec
    env: dict[str, str]
    apt: tuple[str, ...]
    install: tuple[InstallStep, ...]
    tools: tuple[ToolSpec, ...]
    startup_stages: DirectorySpec
    skills: SkillsSpec


class LayerSpec(StrictModel):
    id: str
    rank: int
    env: dict[str, str] = Field(default_factory=dict)
    apt: tuple[str, ...] = ()
    install: tuple[InstallStep, ...] = ()
    files: tuple[FileSpec, ...] = ()
    path_prefixes: tuple[str, ...] = ()


class PlaywrightImageSpec(StrictModel):
    """The Playwright companion image: a standalone base, its env, apt packages and install steps (ADR 0231)."""

    registry: str
    env: dict[str, str]
    apt: tuple[str, ...]
    install: tuple[InstallStep, ...]
    workdir: str


class Manifest(StrictModel):
    version: int
    versions: Versions
    base: BaseSpec
    layers: tuple[LayerSpec, ...]
    playwright_image: PlaywrightImageSpec

    @model_validator(mode="after")
    def validate_manifest(self):
        if self.version != 1:
            raise ValueError(f"unsupported manifest version: {self.version}")

        _require_unique([tool.name for tool in self.base.tools], "tool name")
        _require_unique([tool.install for tool in self.base.tools], "tool install path")
        _require_unique([layer.id for layer in self.layers], "layer id")
        _require_unique([layer.rank for layer in self.layers], "layer rank")

        versions = set(Versions.model_fields)
        for step in (
            *self.base.install,
            *(step for layer in self.layers for step in layer.install),
            *self.playwright_image.install,
        ):
            for reference in _version_references(step):
                if reference not in versions:
                    raise ValueError(f"{step.kind}: unknown version {reference!r}")

        for tool in self.base.tools:
            if not tool.source.is_file():
                raise ValueError(f"tool {tool.name}: source not found: {tool.source}")
        for directory, label in (
            (self.base.startup_stages.source, "startup_stages"),
            (self.base.skills.source, "skills"),
        ):
            if not directory.is_dir():
                raise ValueError(f"{label}: source directory not found: {directory}")
        for layer in self.layers:
            _require_unique(
                [file.name for file in layer.files], f"{layer.id} file name"
            )
            for staged in layer.files:
                if not staged.if_present and not staged.source.is_file():
                    raise ValueError(
                        f"{layer.id}.{staged.name}: source not found: {staged.source}"
                    )
        return self


def _version_references(step: InstallStep) -> tuple[str, ...]:
    if isinstance(step, NodeStep):
        return (step.major,)
    if isinstance(step, DownloadStep):
        digest = step.sha256 or step.sha512 or step.sha1 or ""
        return tuple(name for name in (step.version, digest) if name)
    if isinstance(step, NpmGlobalStep):
        return tuple(package.version for package in step.packages if package.version)
    return ()


def _require_unique(values: list[str | int], what: str) -> None:
    seen: set[str | int] = set()
    for value in values:
        if value in seen:
            raise ValueError(f"duplicate {what}: {value}")
        seen.add(value)


manifest = Manifest.model_validate(load_yaml_file(MANIFEST_PATH))


def manifest_digest() -> str:
    """A short content digest so a workstation can name the exact manifest it was built from."""
    import hashlib

    return hashlib.sha256(MANIFEST_PATH.read_bytes()).hexdigest()[:16]
