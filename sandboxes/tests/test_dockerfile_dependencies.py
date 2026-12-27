"""Agreement: the committed host lock, pyproject and Dockerfile declare the same Python dependencies (ADR 0248)."""

from __future__ import annotations

from pathlib import Path
import re
import tomllib

import pytest

from sandbox.host_service._lock import (
    LOCK_FILENAME,
    HostLockError,
    lock_agreement_problem,
    normalize_name,
    parse_lock_text,
    validate_lock_file,
)

ROOT = Path(__file__).resolve().parents[2]
DOCKERFILE = ROOT / "sandboxes/Dockerfile"
PYPROJECT = ROOT / "pyproject.toml"
LOCK = ROOT / LOCK_FILENAME


def _project_dependencies() -> list[str]:
    with PYPROJECT.open("rb") as handle:
        project = tomllib.load(handle)["project"]
    return [*project["dependencies"], *project["optional-dependencies"]["docs"]]


def test_committed_host_lock_is_hash_verified_and_covers_pyproject_runtime_and_docs():
    entries = validate_lock_file(LOCK)
    assert lock_agreement_problem(LOCK, PYPROJECT) is None
    assert len(entries) >= len(_project_dependencies())
    assert all("==" in line for line in LOCK.read_text(encoding="utf-8").splitlines() if line and not line.startswith(("#", " ", "\\")))
    assert "--hash=sha256:" in LOCK.read_text(encoding="utf-8")


def test_every_pyproject_runtime_and_docs_requirement_has_a_hashed_exact_pin():
    from packaging.requirements import Requirement

    entries = validate_lock_file(LOCK)
    for requirement in _project_dependencies():
        parsed = Requirement(requirement)
        name = normalize_name(parsed.name)
        assert name in entries, f"host lock is missing {name} from pyproject {requirement}"
        assert entries[name]["hashes"]
        assert parsed.specifier.contains(entries[name]["version"], prereleases=True), (
            f"host lock pins {name}=={entries[name]['version']}, outside pyproject {requirement}"
        )


def test_lock_agreement_checks_specifiers_and_requires_pyproject(tmp_path):
    lock = tmp_path / LOCK_FILENAME
    lock.write_bytes(LOCK.read_bytes())
    too_new = tmp_path / "pyproject-newer.toml"
    too_new.write_text('[project]\nname = "x"\ndependencies = ["modal>=99.0"]\n', encoding="utf-8")
    problem = lock_agreement_problem(lock, too_new)
    assert problem is not None and "does not satisfy pyproject requirement" in problem and "modal" in problem

    missing = tmp_path / "missing.toml"
    assert "missing" in (lock_agreement_problem(lock, missing) or "")

    malformed = tmp_path / "pyproject-malformed.toml"
    malformed.write_text('[project]\nname = "x"\ndependencies = ["modal=>=1"]\n', encoding="utf-8")
    assert "Unverifiable pyproject specifier" in (lock_agreement_problem(lock, malformed) or "")


def _agreement_problem(tmp_path, pin: str, requirement: str) -> str | None:
    lock = tmp_path / "synthetic.lock"
    lock.write_text(f"modal=={pin} --hash=sha256:{'a' * 64}\n", encoding="utf-8")
    pyproject = tmp_path / "synthetic-pyproject.toml"
    pyproject.write_text(
        f'[project]\nname = "x"\ndependencies = ["modal{requirement}"]\n', encoding="utf-8"
    )
    return lock_agreement_problem(lock, pyproject)


@pytest.mark.parametrize(
    ("pin", "requirement"),
    [
        ("1!1.2", "==1.2.*"),
        ("1!1.0", "~=1.0"),
        ("1.0.post1", ">1.0"),
        ("1.0a1.dev1", ">=1.0a1"),
        ("1.0.post1.dev1", ">=1.0.post1"),
        ("1.0rc1.post1", "==1.0rc1"),
        ("1.0.post1.dev1", "<1.0.post1"),
        ("0!2.0", "~=1!1.0"),
        ("1.0+abc", "==1.0+abd"),
    ],
)
def test_lock_agreement_refuses_incompatible_pep440_pins(tmp_path, pin, requirement):
    problem = _agreement_problem(tmp_path, pin, requirement)
    assert problem is not None
    assert "does not satisfy pyproject requirement" in problem
    assert "modal" in problem


@pytest.mark.parametrize(
    ("pin", "requirement"),
    [
        ("1!1.2", "!=1.2.*"),
        ("1!1.5", "~=1!1.0"),
        ("1.0a2", ">1.0a1"),
        ("1.0", ">1.0a1"),
        ("1.0.post2", ">1.0.post1"),
        ("1.0.dev2", ">1.0.dev1"),
        ("1.0a1.dev1", "<1.0a1"),
        ("1.0.post0", "<1.0.post1"),
        ("1.0a1.dev1", "==1.0a1.dev1"),
        ("1.0+local", "==1.0"),
        ("1.0+abc", "==1.0+abc"),
        ("1.2", "==1.2.0.*"),
    ],
)
def test_lock_agreement_accepts_satisfied_pep440_pins(tmp_path, pin, requirement):
    assert _agreement_problem(tmp_path, pin, requirement) is None


def test_lock_agreement_refuses_unsupported_specifier_forms(tmp_path):
    for requirement in ("~=1", "~=1.0+abc", ">1.0+abc", "==1.2a1.*", "==1.2.*+abc"):
        problem = _agreement_problem(tmp_path, "1.0", requirement)
        assert problem is not None and "Unverifiable pyproject specifier" in problem


def test_host_lock_validation_refuses_unpinned_or_unhashed_requirements():
    with pytest.raises(HostLockError, match="exact == pin"):
        parse_lock_text("modal>=1.6.4\n")
    with pytest.raises(HostLockError, match="no sha256 hash"):
        parse_lock_text("modal==1.7.1\n")
    with pytest.raises(HostLockError, match="options are not allowed"):
        parse_lock_text("-e .\n")
    with pytest.raises(HostLockError, match="repeats package"):
        parse_lock_text("modal==1.7.1 --hash=sha256:" + "a" * 64 + "\nmodal==1.7.1 --hash=sha256:" + "b" * 64 + "\n")


def test_dockerfile_installs_python_dependencies_only_from_the_hash_verified_lock():
    text = DOCKERFILE.read_text(encoding="utf-8")
    assert "COPY requirements-host.lock /app/requirements-host.lock" in text
    assert "pip install --no-cache-dir --require-hashes -r requirements-host.lock" in text
    assert "pip install --no-cache-dir \\" not in text
    for requirement in _project_dependencies():
        name = re.match(r"^([A-Za-z0-9][A-Za-z0-9._-]*)", requirement).group(1)
        assert f'"{requirement}"' not in text, f"Dockerfile still installs unpinned range {name}"
    assert "pip install --no-cache-dir --no-deps /app" in text


def test_docs_toolchain_is_installed_in_the_backend_base_stage_from_the_lock():
    text = DOCKERFILE.read_text(encoding="utf-8")
    base = text.split("FROM python:3.12-slim AS backend-base", 1)[1].split("FROM backend-base AS t3-host", 1)[0]
    assert "COPY requirements-host.lock /app/requirements-host.lock" in base
    assert "-r requirements-host.lock" in base
    assert "FROM backend-base AS api" in text
