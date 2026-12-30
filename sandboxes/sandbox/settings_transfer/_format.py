"""The Settings Export file: its envelope, its schema version, and reading an older or newer file."""

from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any

from ._plan import InvalidFile

SCHEMA_VERSION = 7
KIND = "software-factory-settings-export"
MAX_DOCUMENT_BYTES = 1_000_000

def _migrate_v1(document: dict[str, Any]) -> dict[str, Any]:
    """Move legacy Writing Model values into the spec section.

    The retired prompt values, Model Fallback section and Work on Issues Template are ignored (ADR 0239 decision 6).
    """
    from sandbox.agent_config._core import load_default

    sections = dict(document["sections"])
    had_factory = "factory_settings" in sections
    old_factory = sections.pop("factory_settings", None)
    moved: dict[str, dict] = {}
    defaults = load_default()
    if isinstance(old_factory, dict):
        from sandbox.agent_config._core import normalize_legacy_writing_model

        sections["factory_settings"] = {}
        if isinstance(old_factory.get("writing_model"), str):
            moved["writing_model"] = normalize_legacy_writing_model(
                {"selected": old_factory["writing_model"]}, defaults["models"]["writing"]
            )
        if "default_repository" in old_factory:
            sections["factory_settings"] = {"default_repository": old_factory["default_repository"]}
    elif had_factory:
        sections["factory_settings"] = old_factory
    # A file that carried no factory record has nothing to migrate. Adding the spec section
    # anyway would make an import of such a file reset every section to the default.
    if had_factory:
        sections["orchestration_spec"] = {
            "customized": moved,
            "following": [name for name in defaults if name not in moved],
        }
    return {**document, "schema_version": 2, "sections": sections}


def _migrate_v2(document: dict[str, Any]) -> dict[str, Any]:
    """Drop the retired subagents section, which held the removed factory subagent defaults."""
    sections = dict(document["sections"])
    spec = sections.get("orchestration_spec")
    if isinstance(spec, dict):
        updated = dict(spec)
        if isinstance(updated.get("customized"), dict):
            updated["customized"] = {
                name: value for name, value in updated["customized"].items() if name != "subagents"
            }
        if isinstance(updated.get("following"), list):
            updated["following"] = [name for name in updated["following"] if name != "subagents"]
        sections["orchestration_spec"] = updated
    return {**document, "schema_version": 3, "sections": sections}


def _migrate_v3(document: dict[str, Any]) -> dict[str, Any]:
    """Turn a full ``models.writing`` copy into the per-entry delta (ADR 0235 decisions 4 and 7).

    The copy is converted once by migrate_writing_entries, which never hides a built-in ID the copy lacks, so
    that entry follows the new Built-in Default. Retired ``models.builder`` catalog content is dropped.
    """
    from pydantic import ValidationError

    from sandbox.agent_config._core import load_default, migrate_writing_entries
    from sandbox.agent_config._models import ModelEntry

    sections = dict(document["sections"])
    spec = sections.get("orchestration_spec")
    if isinstance(spec, dict) and isinstance(spec.get("customized"), dict) and isinstance(spec.get("following"), list):
        defaults = load_default()["models"]
        customized, following = dict(spec["customized"]), list(spec["following"])
        delta = {"overrides": [], "additions": [], "hidden": []}
        missing = object()
        stored = customized.pop("models", missing)
        if stored is not missing:
            if isinstance(stored, dict) and isinstance(stored.get("writing"), list):
                raw_entries = stored["writing"]
                try:
                    entries = [ModelEntry.model_validate(row).model_dump(mode="json") for row in raw_entries]
                except (TypeError, KeyError, ValidationError):
                    # Report the malformed section as skipped by preserving invalid delta content for the reader.
                    delta = {"overrides": raw_entries, "additions": [], "hidden": []}
                else:
                    delta = migrate_writing_entries(entries, defaults["writing"])
            else:
                # A malformed models shape must fail validation in the reader, never silently clear the target delta.
                delta = {"overrides": [{}], "additions": [], "hidden": []}
        sections["orchestration_spec"] = {**spec, "customized": customized, "following": following, "writing_delta": delta}
    return {**document, "schema_version": 4, "sections": sections}


def _migrate_v4(document: dict[str, Any]) -> dict[str, Any]:
    """Drop the retired ``models.builder`` catalog and ``models`` section bookkeeping for schema version 5 (ADR 0239 decision 4)."""
    sections = dict(document["sections"])
    spec = sections.get("orchestration_spec")
    if isinstance(spec, dict):
        updated = dict(spec)
        customized = updated.get("customized")
        following = updated.get("following")
        delta = updated.get("writing_delta")
        if isinstance(following, list) and "models" in following and isinstance(delta, dict) and any(delta.values()):
            raise InvalidFile("The Orchestration Spec lists models as following, so it cannot carry a writing_delta.")
        if isinstance(customized, dict) and "models" in customized:
            updated["customized"] = {name: value for name, value in customized.items() if name != "models"}
        if isinstance(following, list) and "models" in following:
            updated["following"] = [name for name in following if name != "models"]
        sections["orchestration_spec"] = updated
    return {**document, "schema_version": 5, "sections": sections}


def _migrate_v5(document: dict[str, Any]) -> dict[str, Any]:
    """Drop the retired Prompts section from the Orchestration Spec for schema version 6."""
    sections = dict(document["sections"])
    spec = sections.get("orchestration_spec")
    if isinstance(spec, dict):
        updated = dict(spec)
        customized = updated.get("customized")
        following = updated.get("following")
        if isinstance(customized, dict) and "prompts" in customized:
            updated["customized"] = {name: value for name, value in customized.items() if name != "prompts"}
        if isinstance(following, list) and "prompts" in following:
            updated["following"] = [name for name in following if name != "prompts"]
        sections["orchestration_spec"] = updated
    return {**document, "schema_version": 6, "sections": sections}


def _migrate_v6(document: dict[str, Any]) -> dict[str, Any]:
    """Drop retired t3.driver_order and t3.models from the Orchestration Spec for schema version 7."""
    from sandbox.agent_config._models import RETIRED_T3_KEYS

    sections = dict(document["sections"])
    spec = sections.get("orchestration_spec")
    if isinstance(spec, dict):
        updated = dict(spec)
        customized = updated.get("customized")
        if isinstance(customized, dict):
            t3 = customized.get("t3")
            if isinstance(t3, dict) and any(key in t3 for key in RETIRED_T3_KEYS):
                updated["customized"] = {
                    **customized,
                    "t3": {key: value for key, value in t3.items() if key not in RETIRED_T3_KEYS},
                }
        sections["orchestration_spec"] = updated
    return {**document, "schema_version": 7, "sections": sections}


# MIGRATIONS[n] turns a version-n document into version n+1.
MIGRATIONS: dict[int, Callable[[dict[str, Any]], dict[str, Any]]] = {
    1: _migrate_v1, 2: _migrate_v2, 3: _migrate_v3, 4: _migrate_v4, 5: _migrate_v5, 6: _migrate_v6,
}


def build(sections: dict[str, dict]) -> dict:
    stamp = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    return {"kind": KIND, "schema_version": SCHEMA_VERSION, "exported_at": stamp, "sections": sections}


def read(document: Any) -> dict[str, Any]:
    """The document migrated to this backend's schema version; refuses a newer file and anything that is not an export."""
    if not isinstance(document, dict) or document.get("kind") != KIND:
        raise InvalidFile("This is not a Settings Export file.")
    version = document.get("schema_version")
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        raise InvalidFile("The file has no valid schema_version.")
    if version > SCHEMA_VERSION:
        raise InvalidFile(
            f"This file uses schema version {version}, but this Factory understands up to version {SCHEMA_VERSION}. "
            "Update this Factory, then import again."
        )
    if not isinstance(document.get("sections"), dict):
        raise InvalidFile("The file has no sections.")
    while version < SCHEMA_VERSION:
        migrate = MIGRATIONS.get(version)
        if migrate is None:
            raise InvalidFile(f"Schema version {version} can no longer be imported.")
        document = migrate(document)
        version += 1
    sections = document.get("sections")
    if not isinstance(sections, dict):
        raise InvalidFile("The file has no sections.")
    return sections
