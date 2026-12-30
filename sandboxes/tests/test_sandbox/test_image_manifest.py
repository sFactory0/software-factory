"""The image manifest is the one authority for the Shared Base Image (ADR 0162)."""

from __future__ import annotations

import re
import tomllib
from copy import deepcopy
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError
from shared.image._manifest import MANIFEST_PATH, Manifest
from shared.image._versions import VERSION_CONTEXT
from shared.yaml_loader import load_yaml_file, load_yaml_text

SANDBOXES = Path(__file__).resolve().parents[2]
REPO = SANDBOXES.parent
TEMPLATE_RE = re.compile(r"\{\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*\}\}")


def _manifest_data() -> dict:
    return deepcopy(load_yaml_file(MANIFEST_PATH))


def test_the_shipped_manifest_is_version_one():
    data = _manifest_data()
    assert data["version"] == 1
    assert Manifest.model_validate(data).version == 1


def test_a_duplicate_yaml_key_is_rejected():
    with pytest.raises(yaml.constructor.ConstructorError, match="duplicate key 'base'"):
        load_yaml_text("base: {}\nbase: {}\n")


def test_an_unknown_manifest_field_is_rejected():
    data = _manifest_data()
    data["base"]["unexpected"] = True
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        Manifest.model_validate(data)


def test_the_manifest_no_longer_accepts_or_declares_baked_skills():
    data = _manifest_data()
    assert "skills" not in data["base"]
    data["base"]["skills"] = {
        "source": "shared/skills",
        "install": "/root/.agents/skills",
        "prepare": "mkdir -p /root/.gemini/config",
        "links": [],
    }
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        Manifest.model_validate(data)


def test_a_tool_source_must_exist():
    data = _manifest_data()
    data["base"]["tools"][0]["source"] = "shared/does-not-exist.sh"
    with pytest.raises(ValidationError, match="source not found"):
        Manifest.model_validate(data)


def test_an_unknown_version_reference_is_rejected():
    data = _manifest_data()
    data["base"]["install"][0]["major"] = "no_such_version"
    with pytest.raises(ValidationError, match="unknown version 'no_such_version'"):
        Manifest.model_validate(data)


def test_a_node_version_mismatched_with_its_major_is_rejected():
    data = _manifest_data()
    data["versions"]["node_version"] = "25.0.0"
    with pytest.raises(ValidationError, match="does not match node_major"):
        Manifest.model_validate(data)


def test_duplicate_layer_ids_are_rejected():
    data = _manifest_data()
    data["layers"][1]["id"] = data["layers"][0]["id"]
    with pytest.raises(ValidationError, match="duplicate layer id"):
        Manifest.model_validate(data)


def _template_commands(value) -> list[str]:
    if isinstance(value, dict):
        field = {"template": "command", "download": "url"}.get(value.get("kind"))
        commands = [value[field]] if field and isinstance(value.get(field), str) else []
        return commands + [
            text for child in value.values() for text in _template_commands(child)
        ]
    if isinstance(value, list):
        return [text for child in value for text in _template_commands(child)]
    return []


def test_every_template_placeholder_has_a_value():
    names = {
        name
        for command in _template_commands(_manifest_data())
        for name in TEMPLATE_RE.findall(command)
    }
    assert names
    assert names <= set(VERSION_CONTEXT)


def test_the_manifest_ships_with_the_package():
    pyproject = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))
    assert "*.yaml" in pyproject["tool"]["setuptools"]["package-data"]["shared.image"]


def _manifest_sources(value) -> list[str]:
    if isinstance(value, dict):
        sources = [value["source"]] if isinstance(value.get("source"), str) else []
        return sources + [source for child in value.values() for source in _manifest_sources(child)]
    if isinstance(value, list):
        return [source for child in value for source in _manifest_sources(child)]
    return []


def _package_data_matches(relative: str, pattern: str) -> bool:
    """Matches setuptools package-data globs: ``*`` stays in one segment, ``**`` spans segments."""
    parts = pattern.split("/")
    regex = ""
    for index, part in enumerate(parts):
        last = index == len(parts) - 1
        if part == "**":
            regex += ".*" if last else "(?:[^/]+/)*"
        else:
            regex += re.escape(part).replace(r"\*", "[^/]*")
            if not last:
                regex += "/"
    return re.fullmatch(regex, relative) is not None


def test_every_manifest_source_ships_with_its_package():
    """An installed wheel must contain every non-Python asset the manifest validates."""
    pyproject = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))
    package_data = pyproject["tool"]["setuptools"]["package-data"]
    owners = (("shared/image/", "shared.image"), ("scripts/", "scripts"), ("shared/", "shared"))
    checked = 0
    for source in _manifest_sources(_manifest_data()):
        path = SANDBOXES / source
        if path.is_dir() or path.suffix == ".py":
            continue
        prefix, package = next(
            ((prefix, package) for prefix, package in owners if source.startswith(prefix)),
            (None, None),
        )
        assert prefix and package, f"no package owns manifest source {source}"
        relative = source[len(prefix):]
        patterns = package_data.get(package, [])
        assert any(_package_data_matches(relative, pattern) for pattern in patterns), (
            f"{source} is validated from the installed package but pyproject.toml does not include it "
            f"in [tool.setuptools.package-data].{package}"
        )
        checked += 1
    assert checked >= 10
