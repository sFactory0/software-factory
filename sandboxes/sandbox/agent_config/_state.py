"""SQLite persistence and import-once migration for Orchestration Spec sections."""
from __future__ import annotations

from typing import Any

from ._core import custom_record, load_default, normalize_legacy_writing_model, resolve, validate_document
from ._models import AgentConfigRecord

_KEY = "agent_config"


class AgentConfigStateMixin:
    def _ensure_agent_config(self, conn) -> AgentConfigRecord:
        current = self._db_get_singleton(conn, _KEY, AgentConfigRecord)
        if current is not None:
            if "subagents" in current.sections:
                # The subagents section is retired: no factory-wide Subagent Model default remains.
                current.sections.pop("subagents")
                self._db_put_singleton(conn, _KEY, current)
            return current
        defaults = load_default()
        sections: dict[str, Any] = {}
        # Import the old operator values exactly once. The Default Repository and conversation
        # enrollments deliberately remain in their existing records.
        from sandbox.writing_model._settings import FactorySettings
        from sandbox.model_fallback._models import Policy

        factory = self._db_get_singleton(conn, "factory_settings", FactorySettings) or FactorySettings()
        legacy_policy = self._db_get_singleton(conn, "model_fallback", Policy) or Policy()
        writing_candidate = normalize_legacy_writing_model(
            {"selected": factory.writing_model}, defaults["models"]["writing"]
        )
        if writing_candidate["selected"] not in {entry["id"] for entry in defaults["models"]["writing"]}:
            writing_candidate = defaults["writing_model"]
        elif writing_candidate["selected"] == defaults["writing_model"]["selected"] and "effort" not in writing_candidate:
            writing_candidate = defaults["writing_model"]
        prompts = defaults["prompts"].copy()
        prompts["work_on_issues_template"] = factory.work_on_issues_template or prompts["work_on_issues_template"]
        prompts["issue_improvement_prompt"] = factory.issue_improvement_prompt or prompts["issue_improvement_prompt"]
        candidates = {
            "writing_model": writing_candidate,
            "prompts": prompts,
            "fallback": legacy_policy.model_dump(mode="json"),
        }
        for name, content in candidates.items():
            typed = validate_document({**defaults, name: content})[name]
            record = custom_record(typed, defaults[name])
            if record:
                sections[name] = record
        result = AgentConfigRecord(migrated=True, sections=sections)
        self._db_put_singleton(conn, _KEY, result)
        return result

    def _amend_opencode_catalog(self, conn, state: AgentConfigRecord):
        """Add the OpenCode automation model to a Customized t3 section once.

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

    def get_agent_config(self):
        defaults = load_default()
        with self._tx(read_only=True) as conn:
            state = self._db_get_singleton(conn, _KEY, AgentConfigRecord)
        if state is None or "subagents" in state.sections:
            with self._tx() as conn:
                state = self._ensure_agent_config(conn)
        if "t3" in state.sections:
            with self._tx() as conn:
                state = self._amend_opencode_catalog(conn, state)
        effective, statuses = resolve(defaults, state.model_dump(mode="json")["sections"])
        normalized = normalize_legacy_writing_model(effective["writing_model"], effective["models"]["writing"])
        if normalized != effective["writing_model"]:
            effective["writing_model"] = normalized
        return effective, statuses

    def save_agent_config(self, sections: dict[str, Any], *, replace: bool = False):
        defaults = load_default()
        unknown = set(sections) - set(defaults)
        if unknown:
            raise ValueError(f"Unknown section {sorted(unknown)[0]!r}")
        with self._tx() as conn:
            state = self._ensure_agent_config(conn)
            effective, _ = resolve(defaults, state.model_dump(mode="json")["sections"])
            candidate = dict(defaults if replace else effective)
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
            stored = state.model_dump(mode="json")["sections"]
            records = {} if replace else dict(stored)
            for name in sections if not replace else parsed:
                record = custom_record(parsed[name], defaults[name], stored.get(name))
                if record is None:
                    records.pop(name, None)
                else:
                    records[name] = record
            state = AgentConfigRecord(
                migrated=True,
                opencode_model_added=state.opencode_model_added,
                sections=records,
            )
            self._db_put_singleton(conn, _KEY, state)
        return self.get_agent_config()

    def reset_agent_config_section(self, name: str):
        with self._tx() as conn:
            state = self._ensure_agent_config(conn)
            if name not in state.sections:
                return False
            state.sections.pop(name)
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
            record = custom_record(existing.content, defaults[name])
            if record is None:
                state.sections.pop(name, None)
            else:
                state.sections[name] = existing.model_copy(update={"default_hash": record["default_hash"]})
            self._db_put_singleton(conn, _KEY, state)
        return True
