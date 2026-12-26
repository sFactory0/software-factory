"""SQLite persistence and import-once migration for Orchestration Spec sections."""
from __future__ import annotations

from typing import Any

from ._core import (
    canonical, custom_record, load_default, migrate_writing_entries, normalize_legacy_writing_model,
    refuse_writing_save, resolve, section_hash, stored_view, validate_document, without_retired, writing_delta_from,
)
from ._models import RETIRED_PROMPT_KEYS, RETIRED_SECTIONS, AgentConfigRecord, CustomizedSection, WritingDelta

_KEY = "agent_config"


def _migrate_entry_deltas(record: AgentConfigRecord, defaults: dict[str, Any]) -> AgentConfigRecord:
    """Convert a stored full models copy into the per-entry delta, once (ADR 0235 decision 4).

    Matching IDs that differ become overrides and unknown IDs become additions. Built-in IDs missing
    from the stored copy follow the new default, so an older removal may reappear once and can be hidden;
    those IDs are recorded in models_reappeared until the next models save.
    The Builder catalog stays a section-level record, kept only when it differs from the default.
    """
    sections = dict(record.sections)
    writing_delta = record.writing_delta
    models_reappeared = record.models_reappeared
    stored = sections.get("models")
    if stored is not None:
        content = stored.content
        if isinstance(content.get("writing"), list):
            entries, built_in = content["writing"], defaults["models"]["writing"]
            # Built-in IDs absent from the stored copy: the migration brings each back once (ADR 0235 decision 4).
            models_reappeared = writing_delta_from(entries, built_in)["hidden"]
            writing_delta = WritingDelta(**migrate_writing_entries(entries, built_in))
        builder = content.get("builder", defaults["models"]["builder"])
        if canonical(builder) != canonical(defaults["models"]["builder"]):
            sections["models"] = CustomizedSection(
                content={"builder": builder},
                default_hash=section_hash(stored_view("models", defaults["models"])),
                saved_at=stored.saved_at,
            )
        else:
            sections.pop("models")
    return record.model_copy(
        update={
            "sections": sections,
            "writing_delta": writing_delta,
            "models_reappeared": models_reappeared,
            "entry_deltas_migrated": True,
        }
    )


def _has_retired_keys(record: AgentConfigRecord) -> bool:
    prompts = record.sections.get("prompts")
    return any(name in record.sections for name in RETIRED_SECTIONS) or bool(
        prompts and any(key in prompts.content for key in RETIRED_PROMPT_KEYS)
    )


def _drop_retired_keys(record: AgentConfigRecord, defaults: dict[str, Any]) -> None:
    """Remove retired sections and prompt keys in place (ADR 0239 decision 6).

    A stored prompts copy that the removal leaves equal to the Built-in Default follows the default again.
    Otherwise it keeps its recorded default hash, so this cleanup never resets a default-changed flag.
    """
    for name in RETIRED_SECTIONS:
        record.sections.pop(name, None)
    prompts = record.sections.get("prompts")
    if prompts is None or not any(key in prompts.content for key in RETIRED_PROMPT_KEYS):
        return
    kept = {key: value for key, value in prompts.content.items() if key not in RETIRED_PROMPT_KEYS}
    content = {**defaults["prompts"], **kept}
    if canonical(content) == canonical(defaults["prompts"]):
        record.sections.pop("prompts")
    else:
        record.sections["prompts"] = prompts.model_copy(update={"content": content})


class AgentConfigStateMixin:
    def _ensure_agent_config(self, conn) -> AgentConfigRecord:
        current = self._db_get_singleton(conn, _KEY, AgentConfigRecord)
        if current is not None:
            changed = _has_retired_keys(current)
            if changed:
                _drop_retired_keys(current, load_default())
            if not current.entry_deltas_migrated:
                current = _migrate_entry_deltas(current, load_default())
                changed = True
            if changed:
                self._db_put_singleton(conn, _KEY, current)
            return current
        defaults = load_default()
        sections: dict[str, Any] = {}
        # Import the old operator values exactly once. The Default Repository and conversation
        # enrollments deliberately remain in their existing records. The retired Model Fallback
        # policy and Work on Issues Template are not imported (ADR 0239 decision 6).
        from sandbox.writing_model._settings import FactorySettings

        factory = self._db_get_singleton(conn, "factory_settings", FactorySettings) or FactorySettings()
        writing_candidate = normalize_legacy_writing_model(
            {"selected": factory.writing_model}, defaults["models"]["writing"]
        )
        if writing_candidate["selected"] not in {entry["id"] for entry in defaults["models"]["writing"]}:
            writing_candidate = defaults["writing_model"]
        elif writing_candidate["selected"] == defaults["writing_model"]["selected"] and "effort" not in writing_candidate:
            writing_candidate = defaults["writing_model"]
        prompts = defaults["prompts"].copy()
        prompts["issue_improvement_prompt"] = factory.issue_improvement_prompt or prompts["issue_improvement_prompt"]
        candidates = {"writing_model": writing_candidate, "prompts": prompts}
        for name, content in candidates.items():
            typed = validate_document({**defaults, name: content})[name]
            record = custom_record(typed, defaults[name])
            if record:
                sections[name] = record
        result = AgentConfigRecord(migrated=True, entry_deltas_migrated=True, sections=sections)
        self._db_put_singleton(conn, _KEY, result)
        return result

    def _amend_opencode_catalog(self, conn, state: AgentConfigRecord):
        """Add the OpenCode Go model to a Customized t3 section once.

        A customized section never receives default upgrades by itself. This single
        additive amendment makes the new Provider usable without replacing the
        operator's driver order, favorites, or other model choices.
        """
        if state.opencode_model_added:
            return state
        existing = state.sections.get("t3")
        if existing is None:
            return state
        content = existing.content if isinstance(existing.content, dict) else {}
        models = list(content.get("models") or [])
        defaults = load_default()
        entry = next(
            (
                row
                for row in defaults["t3"]["models"]
                if row.get("provider") == "opencode"
                and row.get("model") == "opencode-go/deepseek-v4.1-flash"
            ),
            None,
        )
        if entry is None or any(
            row.get("provider") == entry["provider"]
            and row.get("model") == entry["model"]
            for row in models
            if isinstance(row, dict)
        ):
            return state
        amended = {**content, "models": [*models, entry]}
        try:
            parsed = validate_document({**defaults, "t3": amended})["t3"]
        except ValueError:
            return state
        state.sections["t3"] = existing.model_copy(update={"content": parsed})
        state.opencode_model_added = True
        self._db_put_singleton(conn, _KEY, state)
        return state

    def _current_record(self) -> AgentConfigRecord:
        with self._tx(read_only=True) as conn:
            state = self._db_get_singleton(conn, _KEY, AgentConfigRecord)
        if state is None or _has_retired_keys(state) or not state.entry_deltas_migrated:
            with self._tx() as conn:
                state = self._ensure_agent_config(conn)
        if "t3" in state.sections:
            with self._tx() as conn:
                state = self._amend_opencode_catalog(conn, state)
        return state

    def get_writing_delta(self) -> dict[str, Any]:
        """The stored ``models.writing`` delta as written (ADR 0235 decision 2), for the Settings Export."""
        return self._current_record().writing_delta.model_dump(mode="json")

    def get_saved_writing_model(self) -> dict[str, Any] | None:
        """The stored ``writing_model`` section as saved, which a removed selection keeps (ADR 0235 decision 5)."""
        section = self._current_record().sections.get("writing_model")
        return None if section is None else dict(section.content)

    def get_agent_config(self):
        defaults = load_default()
        dumped = self._current_record().model_dump(mode="json")
        effective, statuses = resolve(defaults, dumped["sections"], dumped["writing_delta"])
        normalized = normalize_legacy_writing_model(effective["writing_model"], effective["models"]["writing"])
        if normalized != effective["writing_model"]:
            effective["writing_model"] = normalized
        return effective, statuses

    def get_writing_base_hash(self) -> str:
        """Hash of the Built-in Default writing catalog and the stored delta. A view sends it back, and a catalog save from an older view is refused (ADR 0235 decision 2).

        The stored delta is covered too: a hide or addition saved elsewhere makes an older view stale, so its save cannot overwrite it.
        """
        return section_hash({"built_in": load_default()["models"]["writing"], "delta": self.get_writing_delta()})

    def get_shadowed_writing_additions(self) -> list[str]:
        """Stored additions whose IDs a later Built-in Default added; the merge makes each an override (ADR 0235 decision 3)."""
        built_in = {entry["id"] for entry in load_default()["models"]["writing"]}
        return [row.id for row in self._current_record().writing_delta.additions if row.id in built_in]

    def get_models_reappeared(self) -> list[str]:
        """Built-in models.writing IDs that the one-time migration brought back, until the next models save."""
        with self._tx(read_only=True) as conn:
            state = self._db_get_singleton(conn, _KEY, AgentConfigRecord)
        if state is None or not state.entry_deltas_migrated:
            with self._tx() as conn:
                state = self._ensure_agent_config(conn)
        return list(state.models_reappeared)

    def save_agent_config(self, sections: dict[str, Any], *, replace: bool = False, writing_delta: dict[str, Any] | None = None):
        """Save sections. An explicit ``writing_delta`` (a validated import) is stored as given, never derived from the catalog."""
        sections = without_retired(sections)
        defaults = load_default()
        unknown = set(sections) - set(defaults)
        if unknown:
            raise ValueError(f"Unknown section {sorted(unknown)[0]!r}")
        with self._tx() as conn:
            state = self._ensure_agent_config(conn)
            dumped = state.model_dump(mode="json")
            stored = dumped["sections"]
            effective, _ = resolve(defaults, stored, dumped["writing_delta"])
            candidate = dict(defaults if replace else effective)
            if replace and "models" not in sections:
                # A replace that omits models keeps the stored catalog: its writing delta, Builder record and notice (ADR 0235 decision 1).
                candidate["models"] = effective["models"]
            candidate.update(sections)
            if not replace and "writing_model" not in sections:
                candidate["writing_model"] = normalize_legacy_writing_model(
                    candidate["writing_model"], candidate["models"]["writing"]
                )
                if "models" not in sections and candidate["writing_model"].get("selected") not in {
                    entry["id"] for entry in candidate["models"]["writing"]
                }:
                    # A retired selection (such as MiMo) stays in writing_model until replaced without blocking unrelated section saves.
                    candidate["writing_model"] = defaults["writing_model"]
            parsed = validate_document(candidate)
            # Any save that changes the catalog (a models save or an explicit import delta) is a models save. A replace that
            # omits models keeps the stored catalog, so it is not one.
            saves_models = "models" in sections or writing_delta is not None
            if writing_delta is not None:
                delta = WritingDelta(**writing_delta)
            elif saves_models:
                pinned = frozenset(row["id"] for row in dumped["writing_delta"]["overrides"])
                delta = WritingDelta(**writing_delta_from(parsed["models"]["writing"], defaults["models"]["writing"], pinned))
            else:
                delta = WritingDelta(**dumped["writing_delta"])
            # A new selection must name a catalog entry. The saved selection may stay while this save removes its
            # entry: a raw or imported document (replace), or a models save that names no selection. It then falls
            # back with a notice (ADR 0235 decisions 5-6). An explicit unknown selection is still refused.
            saved_selection = (stored.get("writing_model") or {}).get("content", {}).get("selected")
            refuse_writing_save(
                parsed, delta.hidden, defaults["writing_model"]["selected"], saved_selection,
                carries_saved_selection=replace or ("models" in sections and "writing_model" not in sections),
            )
            # A replace that omits models keeps the stored models record as saved, so its default hash and saved time stay
            # and no default-changed flag clears silently (ADR 0155 decision 3).
            keeps_models = "models" not in sections
            records = {} if replace else dict(stored)
            if replace and keeps_models and "models" in stored:
                records["models"] = stored["models"]
            for name in parsed if replace else sections:
                if keeps_models and name == "models":
                    continue
                record = custom_record(stored_view(name, parsed[name]), stored_view(name, defaults[name]), stored.get(name))
                if record is None:
                    records.pop(name, None)
                else:
                    records[name] = record
            state = AgentConfigRecord(
                migrated=True,
                opencode_model_added=state.opencode_model_added,
                entry_deltas_migrated=True,
                writing_delta=delta,
                # A models save shows the operator the catalog, so it clears the notice. A hide is a models save, so it
                # drops the hidden ID from the notice too. A refused save raised above and keeps the list.
                models_reappeared=[] if saves_models else state.models_reappeared,
                sections=records,
            )
            self._db_put_singleton(conn, _KEY, state)
        return self.get_agent_config()

    def reset_agent_config_section(self, name: str):
        with self._tx() as conn:
            state = self._ensure_agent_config(conn)
            clears_delta = name == "models" and state.writing_delta != WritingDelta()
            clears_reappeared = name == "models" and bool(state.models_reappeared)
            if name not in state.sections and not clears_delta and not clears_reappeared:
                return False
            state.sections.pop(name, None)
            if name == "models":
                state.writing_delta = WritingDelta()
                # The reappeared notice describes entries this reset just removed from the stored state.
                state.models_reappeared = []
            self._db_put_singleton(conn, _KEY, state)
        return True

    def keep_agent_config_section(self, name: str) -> bool:
        """Keep a Customized Section and acknowledge the current Built-in Default hash."""
        defaults = load_default()
        if name not in defaults:
            raise ValueError(f"Unknown section {name!r}")
        with self._tx() as conn:
            state = self._ensure_agent_config(conn)
            existing = state.sections.get(name)
            if existing is None:
                return False
            record = custom_record(existing.content, stored_view(name, defaults[name]))
            if record is None:
                state.sections.pop(name, None)
            else:
                state.sections[name] = existing.model_copy(update={"default_hash": record["default_hash"]})
            self._db_put_singleton(conn, _KEY, state)
        return True
