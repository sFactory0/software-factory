"""The Settings Export file: its envelope, its schema version, and reading an older or newer file."""

from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any

from ._plan import InvalidFile

SCHEMA_VERSION = 3
KIND = "software-factory-settings-export"
MAX_DOCUMENT_BYTES = 1_000_000

def _migrate_v1(document: dict[str, Any]) -> dict[str, Any]:
    """Move legacy Writing Model, prompts, and fallback values into the spec section."""
    from sandbox.agent_config._core import load_default

    sections = dict(document["sections"])
    had_factory = "factory_settings" in sections
    old_factory = sections.pop("factory_settings", None)
    fallback = sections.pop("model_fallback", None)
    moved: dict[str, dict] = {}
    defaults = load_default()
    if isinstance(old_factory, dict):
        from sandbox.agent_config._core import normalize_legacy_writing_model

        sections["factory_settings"] = {}
        if isinstance(old_factory.get("writing_model"), str):
            moved["writing_model"] = normalize_legacy_writing_model(
                {"selected": old_factory["writing_model"]}, defaults["models"]["writing"]
            )
        prompt_values = {
            name: defaults["prompts"][name] if old_factory[name] is None else old_factory[name]
            for name in ("work_on_issues_template", "issue_improvement_prompt")
            if name in old_factory
        }
        if prompt_values:
            moved["prompts"] = {**defaults["prompts"], **prompt_values}
        if "default_repository" in old_factory:
            sections["factory_settings"] = {"default_repository": old_factory["default_repository"]}
    elif had_factory:
        sections["factory_settings"] = old_factory
    if isinstance(fallback, dict):
        moved["fallback"] = fallback
    elif fallback is not None:
        raise InvalidFile("The Model Fallback section must be an object.")
    # A file that carried neither moved section has nothing to migrate. Adding the spec section
    # anyway would make an import of such a file reset every section to the default.
    if had_factory or fallback is not None:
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


# MIGRATIONS[n] turns a version-n document into version n+1.
MIGRATIONS: dict[int, Callable[[dict[str, Any]], dict[str, Any]]] = {1: _migrate_v1, 2: _migrate_v2}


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
