"""Copies the payload files of a project's installed factory packages into its checkout (ADR 0137, ADR 0138 step 4).

A payload file ships in the owning package's `payload/` folder and lands at the same relative path in the
project. The files come from the package installed in `node_modules`, so a project is synced to the version
it has installed, using that version's payload contract from the registry. An existing file that differs and is
not the factory's (no "Factory-owned" header, not a released headerless version) is the project's own: sync stops
before writing anything unless `overwrite` names it (ADR 0144 decision 4). Nothing here touches the network,
GitHub or the Project Store.
"""

from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from sandbox.projects._ownership import is_factory_file
from sandbox.projects._registry import FeatureRegistry, RegisteredFeature
from sandbox.projects._scan import DEPENDENCY_SECTIONS

PAYLOAD_FOLDER = "payload"
# Directories that never hold a project's own package.json files.
_SKIPPED_DIRS = frozenset({".git", "node_modules", ".next", ".turbo", ".expo"})


class SyncError(ValueError):
    """The payload files cannot be read or written safely."""


class ProjectOwnedFilesError(SyncError):
    """Existing files differ from the factory's and are not the factory's: nothing was written."""

    def __init__(self, paths: Iterable[str]):
        self.paths = tuple(paths)
        super().__init__(
            f"{', '.join(self.paths)}: existing file(s) that are not the factory's (they differ from the payload and do "
            'not start with the "Factory-owned" header). Nothing was written. Move the project\'s own content into its '
            "own file, then run sync again, or pass --overwrite <path> for each file to replace it."
        )


@dataclass(frozen=True)
class InstalledPackage:
    feature_id: str
    alias: str
    version: str
    registry_version: str
    root: Path
    declared_in: tuple[str, ...]


@dataclass(frozen=True)
class PayloadFile:
    feature_id: str
    path: str
    source: Path


@dataclass(frozen=True)
class FileChange:
    feature_id: str
    path: str
    # In a check: "missing" (absent from the project), "same", "differs" (the factory's older copy, a sync updates it)
    # or "not-factory" (the project's own file, a sync refuses it). After a sync: "added", "updated", "same" or
    # "overwritten" (a project's own file replaced because `overwrite` named it).
    status: str


@dataclass(frozen=True)
class SyncReport:
    packages: tuple[InstalledPackage, ...]
    changes: tuple[FileChange, ...]
    ignored: tuple[str, ...]
    skipped: tuple[str, ...]
    applied: bool

    @property
    def differing(self) -> tuple[FileChange, ...]:
        return tuple(change for change in self.changes if change.status != "same")

    @property
    def not_factory(self) -> tuple[FileChange, ...]:
        return tuple(change for change in self.changes if change.status == "not-factory")


def _safe_relative(path: str) -> PurePosixPath:
    pure = PurePosixPath(path)
    if not path or "\\" in path or pure.is_absolute() or ".." in pure.parts or "" in path.split("/"):
        raise SyncError(f"Payload path must stay inside the project: {path!r}")
    return pure


def _package_manifests(project: Path) -> list[Path]:
    found: list[Path] = []
    for current, dirs, files in os.walk(project):
        dirs[:] = sorted(name for name in dirs if name not in _SKIPPED_DIRS and not Path(current, name).is_symlink())
        if "package.json" in files and not Path(current, "package.json").is_symlink():
            found.append(Path(current) / "package.json")
    return found


def _dependencies(manifest: Path) -> dict[str, str]:
    try:
        data = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    merged: dict[str, str] = {}
    if isinstance(data, dict):
        for section in DEPENDENCY_SECTIONS:
            block = data.get(section)
            if isinstance(block, dict):
                merged.update({str(name): str(spec) for name, spec in block.items()})
    return merged


def _locate(start: Path, project: Path, alias: str) -> Path | None:
    """The `node_modules/<alias>` directory Node would resolve from `start`, stopping at the project root."""
    for directory in (start, *start.parents):
        candidate = directory / "node_modules" / alias
        if candidate.is_dir():
            return candidate.resolve()
        if directory == project:
            break
    return None


def installed_packages(project: Path, registry: FeatureRegistry) -> tuple[list[InstalledPackage], list[str]]:
    """The factory packages the project declares as `@repo/<service>` and has installed, plus notes on ones skipped.

    A dependency counts only when it is declared in a package.json and resolves to the registry's package name.
    A workspace link (`workspace:`) or a package of another name under the same alias is not the factory's
    package and is skipped with a note. A declared package that is not installed is an error.
    """
    project = project.resolve()
    manifests = _package_manifests(project)
    declared = {manifest: _dependencies(manifest) for manifest in manifests}
    packages: list[InstalledPackage] = []
    skipped: list[str] = []
    for feature in registry.features.values():
        alias = feature.alias
        if alias is None:
            continue
        roots: dict[Path, list[str]] = {}
        for manifest, dependencies in declared.items():
            spec = dependencies.get(alias)
            if spec is None or spec.startswith("workspace:"):
                continue
            where = manifest.parent.relative_to(project).as_posix() or "."
            root = _locate(manifest.parent, project, alias)
            if root is None:
                raise SyncError(
                    f"{alias} is declared in {where}/package.json but not installed; "
                    "install the project's dependencies, then run sync again."
                )
            roots.setdefault(root, []).append(where)
        packages.extend(_resolve_installs(feature, alias, roots, skipped))
    return packages, skipped


def _resolve_installs(feature: RegisteredFeature, alias: str, roots: dict[Path, list[str]],
                      skipped: list[str]) -> list[InstalledPackage]:
    candidates: list[InstalledPackage] = []
    for root, declared_in in roots.items():
        try:
            manifest = json.loads((root / "package.json").read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise SyncError(f"Cannot read {alias}'s package.json in {root}: {exc}") from exc
        if manifest.get("name") != feature.package:
            skipped.append(f"{alias} is {manifest.get('name')!r}, not {feature.package}; not synced")
            continue
        candidates.append(InstalledPackage(
            feature_id=feature.feature_id, alias=alias, version=str(manifest.get("version", "")),
            registry_version=feature.version, root=root, declared_in=tuple(sorted(declared_in)),
        ))
    versions = {candidate.version for candidate in candidates}
    if len(versions) > 1:
        raise SyncError(f"{alias} is installed at several versions ({', '.join(sorted(versions))}); "
                        "the payload files would differ by workspace.")
    return candidates[:1]


def payload_files(package: InstalledPackage, feature: RegisteredFeature) -> tuple[list[PayloadFile], list[str]]:
    """The installed version's payload files read from the package, and shipped files the registry does not list."""
    folder = package.root / PAYLOAD_FOLDER
    wanted = [_safe_relative(path).as_posix() for path in feature.payload_for(package.version)]
    if wanted and not folder.is_dir():
        raise SyncError(f"Installed {package.alias} {package.version} ships no {PAYLOAD_FOLDER}/ folder; upgrade it.")
    files: list[PayloadFile] = []
    for path in wanted:
        source = folder / path
        if source.is_symlink() or not source.is_file() or not source.resolve().is_relative_to(folder.resolve()):
            raise SyncError(f"Installed {package.alias} {package.version} does not ship payload file {path}; upgrade it.")
        files.append(PayloadFile(package.feature_id, path, source))
    shipped = []
    if folder.is_dir():
        for current, dirs, names in os.walk(folder):
            dirs.sort()
            shipped += [(Path(current, name).relative_to(folder)).as_posix() for name in sorted(names)]
    return files, sorted(set(shipped) - set(wanted))


def _destination(project: Path, path: str) -> Path:
    destination = project / path
    if not destination.parent.resolve().is_relative_to(project.resolve()):
        raise SyncError(f"Payload file {path} would be written outside the project.")
    if destination.is_dir() and not destination.is_symlink():
        raise SyncError(f"Payload file {path} is a directory in the project.")
    return destination


def _status(destination: Path, source: Path, path: str) -> str:
    if destination.is_symlink():
        return "not-factory"
    if not destination.exists():
        return "missing"
    existing = destination.read_bytes()
    if existing == source.read_bytes():
        return "same"
    return "differs" if is_factory_file(path, existing) else "not-factory"


def _write(destination: Path, source: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=destination.parent, prefix=f".{destination.name}.", suffix=".sync")
    try:
        with os.fdopen(handle, "wb") as out:
            out.write(source.read_bytes())
        os.chmod(temporary, source.stat().st_mode & 0o777)
        os.replace(temporary, destination)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


_APPLIED = {"missing": "added", "differs": "updated", "not-factory": "overwritten", "same": "same"}


def _overwrite_paths(overwrite: Iterable[str], wanted: list[PayloadFile]) -> frozenset[str]:
    paths = frozenset(_safe_relative(path.removeprefix("./")).as_posix() for path in overwrite)
    unknown = sorted(paths - {file.path for file in wanted})
    if unknown:
        raise SyncError(f"--overwrite names {', '.join(unknown)}, which is not a payload file of an installed package.")
    return paths


def sync_project(project: Path, registry: FeatureRegistry, *, check: bool = False,
                 overwrite: Iterable[str] = (), optional: Iterable[str] = ()) -> SyncReport:
    """Compare each installed factory package's payload files with the project and, unless `check`, copy the differing ones.

    Every file is read, classified and validated before the first write, so an error leaves the project untouched. A
    differing file that is not the factory's (`_ownership`) stops the run with `ProjectOwnedFilesError` unless its
    payload path is in `overwrite`. A check never writes and reports such a file as "not-factory".
    """
    packages, skipped = installed_packages(project, registry)
    wanted: list[PayloadFile] = []
    ignored: list[str] = []
    for package in packages:
        files, extra = payload_files(package, registry.features[package.feature_id])
        wanted += files
        ignored += [f"{package.alias}: {name}" for name in extra]
    seen: dict[str, str] = {}
    for file in wanted:
        if file.path in seen:
            raise SyncError(f"{file.path} is a payload file of both {seen[file.path]} and {file.feature_id}.")
        seen[file.path] = file.feature_id
    allowed = _overwrite_paths(overwrite, wanted)
    optional_paths = frozenset(_safe_relative(path.removeprefix("./")).as_posix() for path in optional)
    project = project.resolve()
    statuses = [(file, _status(_destination(project, file.path), file.source, file.path)) for file in wanted]
    if check:
        changes = tuple(
            FileChange(file.feature_id, file.path, "same" if status == "missing" and file.path in optional_paths else status)
            for file, status in statuses
        )
        return SyncReport(tuple(packages), changes, tuple(ignored), tuple(skipped), applied=False)
    refused = [file.path for file, status in statuses if status == "not-factory" and file.path not in allowed]
    if refused:
        raise ProjectOwnedFilesError(refused)
    changes = []
    for file, status in statuses:
        if status == "missing" and file.path in optional_paths:
            changes.append(FileChange(file.feature_id, file.path, "same"))
            continue
        if status != "same":
            _write(project / file.path, file.source)
        changes.append(FileChange(file.feature_id, file.path, _APPLIED[status]))
    return SyncReport(tuple(packages), tuple(changes), tuple(ignored), tuple(skipped), applied=True)
