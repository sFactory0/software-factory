"""The Factory Settings export now contains only the Default Repository."""

from sandbox.writing_model import FactorySettings

from ._plan import FieldChange, SectionPlan, Skipped, change_of

ID = "factory_settings"
LABEL = "Default Repository"

_FIELDS = (("default_repository", "Default Repository"),)
_KNOWN = {name for name, _ in _FIELDS}
# Retired by ADR 0239 decision 5 and the Prompts retirement: an older file may still carry these keys, and they are ignored, not skipped.
_RETIRED = {"work_on_issues_template", "issue_improvement_prompt"}
NOT_IN_CATALOG = (
    "This repository is not in this Factory's Repository Catalog. "
    "Connect GitHub and refresh the Repository Catalog, then import again."
)


def export(store) -> dict:
    """Export only the setting that remains in this record; moved values come from the spec."""
    saved = store.get_factory_settings()
    return {"default_repository": saved.default_repository} if saved.default_repository_set else {}


def _repository(store, value) -> str | None:
    """The catalog's spelling of ``value``; raises ``ValueError`` with the reason when it cannot be used."""
    if not isinstance(value, str):
        raise ValueError("The repository must be written as owner/name.")
    from sandbox.apps._github_repos import normalize_repo_spec

    try:
        full, _, _ = normalize_repo_spec(value)
    except ValueError:
        raise ValueError("The repository must be written as owner/name.") from None
    match = next((repo for repo in store.get_repo_catalog().repos if repo.full_name.lower() == full.lower()), None)
    if match is None:
        raise ValueError(NOT_IN_CATALOG)
    return match.full_name


def _view(record: FactorySettings) -> dict:
    values = {"default_repository": record.default_repository}
    if not record.default_repository_set:
        del values["default_repository"]
    return values


def plan(store, incoming: dict) -> SectionPlan:
    current = store.get_factory_settings()
    skipped = [
        Skipped(name, "This Factory does not know this setting.")
        for name in incoming if name not in _KNOWN | _RETIRED
    ]
    keep: set[str] = set()
    values: dict = {}

    if "default_repository" not in incoming:
        values["default_repository"] = None
        values["default_repository_set"] = False
    elif incoming["default_repository"] in (None, ""):
        values["default_repository"], values["default_repository_set"] = None, True
    else:
        try:
            values["default_repository"], values["default_repository_set"] = _repository(store, incoming["default_repository"]), True
        except ValueError as exc:
            skipped.append(Skipped("Default Repository", str(exc)))
            keep.add("default_repository")
    def build(base: FactorySettings) -> FactorySettings:
        # A skipped field keeps whatever this host already has; everything else is replaced.
        held = {name: getattr(base, name) for name in keep}
        if "default_repository" in keep:
            held["default_repository_set"] = base.default_repository_set
        moved = {"writing_model": base.writing_model}
        return FactorySettings(**(moved | values | held))

    target = build(current)
    before, after = _view(current), _view(target)
    fields = [
        FieldChange(name, label, before.get(name), after.get(name),
                    change_of(before.get(name), after.get(name), has_current=name in before, has_incoming=name in after))
        for name, label in _FIELDS if name in before or name in after
    ]
    status = "unchanged" if before == after else ("changed" if current.updated_at else "new")
    result = SectionPlan(ID, LABEL, status, fields=fields, skipped=skipped)
    if status != "unchanged":
        result.apply = lambda: _apply_repository(store, build(current))
    return result


def _apply_repository(store, target: FactorySettings) -> None:
    """Write the retained field without syncing stale compatibility values back into the spec."""
    from datetime import datetime, timezone

    stamp = datetime.now(timezone.utc).isoformat()
    record = target.model_copy(update={"updated_at": stamp})
    with store._tx() as conn:
        store._db_put_singleton(conn, "factory_settings", record, updated_at=stamp)
