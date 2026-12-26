"""Raw YAML delta view, stale full-catalog saves, validate and save parity, and the addition notice (ADR 0235)."""

import copy

import pytest
import yaml as pyyaml
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sandbox.agent_config import _routes, _state
from sandbox.agent_config._core import load_default, section_hash
from sandbox.agent_config._models import AgentConfigRecord, CustomizedSection
from sandbox.apps._store import FactoryStateStore

pytestmark = pytest.mark.slow_sandbox

PROMPT = {"issue_improvement_prompt": "Operator prompt"}


def _entry(entry_id: str, **changes):
    base = next(row for row in load_default()["models"]["writing"] if row["id"] == entry_id)
    return {**base, **changes}


def _client(monkeypatch, store) -> TestClient:
    monkeypatch.setattr(_routes, "_store", lambda: store)
    app = FastAPI()
    app.include_router(_routes.router)
    return TestClient(app)


def _deploy(monkeypatch, change) -> None:
    """A Built-in Default that changed on deploy, patched where the store and the routes read it."""
    changed = copy.deepcopy(load_default())
    change(changed)
    monkeypatch.setattr(_state, "load_default", lambda: changed)
    monkeypatch.setattr(_routes, "load_default", lambda: changed)


def _save_writing(store, writing: list) -> None:
    store.save_agent_config({"models": {"builder": load_default()["models"]["builder"], "writing": writing}})


def _customized(store) -> None:
    """An override of claude-haiku, one custom addition, and the built-in codex-luna and opencode-go-deepseek left out (hidden)."""
    _save_writing(store, [
        _entry("antigravity-helium"),
        _entry("claude-haiku", label="Mine"),
        {**_entry("codex-luna"), "id": "custom", "model": "custom-model"},
    ])


# --- S1: the raw YAML carries the stored delta -------------------------------------------------------------------

def test_the_raw_view_carries_the_stored_delta_while_the_structured_catalog_stays_merged(tmp_path, monkeypatch):
    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    _customized(store)

    body = _client(monkeypatch, store).get("/api/agent-config").json()

    writing = pyyaml.safe_load(body["yaml"])["models"]["writing"]
    assert [row["id"] for row in writing["overrides"]] == ["claude-haiku"]
    assert [row["id"] for row in writing["additions"]] == ["custom"]
    assert sorted(writing["hidden"]) == ["codex-luna", "opencode-go-deepseek"]
    assert [row["id"] for row in body["document"]["models"]["writing"]] == ["antigravity-helium", "claude-haiku", "custom"]
    # The Built-in Default has no delta, so the raw Built-in Default diff shows exactly what the operator changed.
    assert pyyaml.safe_load(body["default_yaml"])["models"]["writing"] == {"overrides": [], "additions": [], "hidden": []}


def test_a_raw_delta_round_trips_without_changing_the_stored_state(tmp_path, monkeypatch):
    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    _customized(store)
    client = _client(monkeypatch, store)
    before = client.get("/api/agent-config").json()
    stored_before = store.get_writing_delta()

    saved = client.put("/api/agent-config", json={"yaml": before["yaml"], "base_writing_hash": before["writing_base_hash"]})

    assert saved.status_code == 200
    assert store.get_writing_delta() == stored_before
    assert saved.json()["document"]["models"] == before["document"]["models"]


def test_a_raw_save_of_a_full_catalog_still_converts_to_a_delta_that_hides_the_absent_entry(tmp_path, monkeypatch):
    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    client = _client(monkeypatch, store)
    view = client.get("/api/agent-config").json()
    full = copy.deepcopy(view["document"])
    full["models"]["writing"] = [row for row in full["models"]["writing"] if row["id"] != "opencode-go-deepseek"]

    saved = client.put("/api/agent-config", json={
        "yaml": pyyaml.safe_dump(full, sort_keys=False), "base_writing_hash": view["writing_base_hash"],
    })

    assert saved.status_code == 200
    assert store.get_writing_delta()["hidden"] == ["opencode-go-deepseek"]


@pytest.mark.parametrize("channel", ["sections", "yaml"])
def test_a_full_catalog_save_that_names_no_built_in_base_is_refused_as_precondition_required(tmp_path, monkeypatch, channel):
    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    client = _client(monkeypatch, store)
    document = client.get("/api/agent-config").json()["document"]
    _deploy(monkeypatch, lambda changed: changed["models"]["writing"].append(_newcomer()))
    payload = (
        {"sections": {"models": document["models"]}} if channel == "sections"
        else {"yaml": pyyaml.safe_dump(document, sort_keys=False)}
    )

    refused = client.put("/api/agent-config", json=payload)

    assert refused.status_code == 428
    assert store.get_writing_delta() == {"overrides": [], "additions": [], "hidden": []}


def test_a_raw_delta_entry_missing_required_fields_is_refused_with_its_path(tmp_path, monkeypatch):
    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    client = _client(monkeypatch, store)
    raw = pyyaml.safe_load(client.get("/api/agent-config").json()["yaml"])
    raw["models"]["writing"]["overrides"] = [{"id": "claude-haiku"}]

    refused = client.put("/api/agent-config", json={"yaml": pyyaml.safe_dump(raw, sort_keys=False)})

    assert refused.status_code == 400
    paths = [error["path"] for error in refused.json()["detail"]["errors"]]
    assert "models.writing.overrides.0.label" in paths
    assert store.get_writing_delta()["overrides"] == []


def test_the_launch_compiler_reads_the_customized_catalog_from_the_raw_view_not_the_built_in_default(tmp_path, monkeypatch):
    """A launch fetches the raw view over HTTP; a delta there must not fail validation and fall back to the Built-in Default."""
    import modal

    from sandbox.agent_config import _compiler

    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    _customized(store)
    body = _client(monkeypatch, store).get("/api/agent-config").json()

    class Response:
        def json(self):
            return body

        def raise_for_status(self):
            return None

    monkeypatch.delenv("FACTORY_BACKEND_LOCAL", raising=False)
    # A local run fetches the host's spec over HTTP; a run inside Modal reads its own store instead.
    monkeypatch.setattr(modal, "is_local", lambda: True)
    monkeypatch.setattr("httpx.get", lambda *args, **kwargs: Response())
    document, warning = _compiler.resolve_effective_spec({
        "MODAL_SANDBOX_ENDPOINT_URL": "https://factory.example.test",
        "WEB_UI_USERNAME": "operator",
        "WEB_UI_PASSWORD": "synthetic-password",
    })

    assert warning is None
    assert [row["id"] for row in document["models"]["writing"]] == ["antigravity-helium", "claude-haiku", "custom"]
    assert document["models"]["writing"][1]["label"] == "Mine"


# --- S3: a full-catalog save from a stale view is refused, not turned into a hide --------------------------------

def _view(client) -> dict:
    """What the Orchestration editor holds after a load: the full document and the built-in writing hash it was loaded with."""
    body = client.get("/api/agent-config").json()
    return {"document": body["document"], "base": body["writing_base_hash"]}


def _newcomer() -> dict:
    return {**_entry("codex-luna"), "id": "codex-next", "model": "gpt-next", "label": "Codex · Next"}


@pytest.mark.parametrize("channel", ["sections", "yaml"])
def test_a_full_catalog_save_from_a_stale_view_is_refused_and_does_not_hide_the_new_built_in_entry(
    tmp_path, monkeypatch, channel
):
    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    client = _client(monkeypatch, store)
    stale = _view(client)
    _deploy(monkeypatch, lambda changed: changed["models"]["writing"].append(_newcomer()))

    if channel == "sections":
        payload = {"sections": {"models": stale["document"]["models"]}, "base_writing_hash": stale["base"]}
    else:
        payload = {"yaml": pyyaml.safe_dump(stale["document"], sort_keys=False), "base_writing_hash": stale["base"]}
    refused = client.put("/api/agent-config", json=payload)

    assert refused.status_code == 409
    assert "Reload" in refused.json()["detail"]
    assert store.get_writing_delta() == {"overrides": [], "additions": [], "hidden": []}
    assert "codex-next" in [row["id"] for row in client.get("/api/agent-config").json()["document"]["models"]["writing"]]


def test_a_full_catalog_save_from_a_reloaded_view_keeps_the_new_built_in_entry(tmp_path, monkeypatch):
    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    client = _client(monkeypatch, store)
    _deploy(monkeypatch, lambda changed: changed["models"]["writing"].append(_newcomer()))
    fresh = _view(client)

    saved = client.put("/api/agent-config", json={
        "sections": {"models": fresh["document"]["models"]}, "base_writing_hash": fresh["base"],
    })

    assert saved.status_code == 200
    assert "codex-next" not in store.get_writing_delta()["hidden"]
    assert "codex-next" in [row["id"] for row in saved.json()["document"]["models"]["writing"]]


def test_a_save_that_leaves_the_catalog_alone_is_not_refused_from_a_stale_view(tmp_path, monkeypatch):
    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    client = _client(monkeypatch, store)
    stale = _view(client)
    _deploy(monkeypatch, lambda changed: changed["models"]["writing"].append(_newcomer()))

    saved = client.put("/api/agent-config", json={"sections": {"prompts": PROMPT}, "base_writing_hash": stale["base"]})

    assert saved.status_code == 200
    assert store.get_writing_delta()["hidden"] == []


@pytest.mark.parametrize("other_session", ["hide", "addition"])
@pytest.mark.parametrize("channel", ["sections", "yaml"])
def test_a_full_catalog_save_stale_by_another_sessions_hide_or_addition_is_refused_and_stores_nothing(
    tmp_path, monkeypatch, channel, other_session
):
    """The base covers the stored delta, so a hide (restored by the save) or an addition (deleted by it) saved elsewhere is kept (#937)."""
    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    client = _client(monkeypatch, store)
    stale = _view(client)
    built_in = load_default()["models"]["writing"]
    if other_session == "hide":
        _save_writing(store, [row for row in built_in if row["id"] != "codex-luna"])
    else:
        _save_writing(store, [*built_in, {**_entry("codex-luna"), "id": "custom", "model": "custom-model"}])
    stored_before = store.get_writing_delta()

    if channel == "sections":
        payload = {"sections": {"models": stale["document"]["models"]}, "base_writing_hash": stale["base"]}
    else:
        payload = {"yaml": pyyaml.safe_dump(stale["document"], sort_keys=False), "base_writing_hash": stale["base"]}
    refused = client.put("/api/agent-config", json=payload)

    assert refused.status_code == 409
    assert store.get_writing_delta() == stored_before


def test_a_stale_delta_form_yaml_save_is_refused_and_validate_reports_the_same_refusal(tmp_path, monkeypatch):
    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    client = _client(monkeypatch, store)
    stale = client.get("/api/agent-config").json()
    _save_writing(store, [row for row in load_default()["models"]["writing"] if row["id"] != "codex-luna"])
    payload = {"yaml": stale["yaml"], "base_writing_hash": stale["writing_base_hash"]}

    refused = client.put("/api/agent-config", json=payload)

    # The stale delta would restore the hide another session saved, so it is refused and nothing is stored (#937).
    assert refused.status_code == 409
    assert store.get_writing_delta()["hidden"] == ["codex-luna"]
    assert client.post("/api/agent-config/validate", json=payload).json() == _models_refusal(refused.json()["detail"])


def test_a_delta_form_yaml_save_that_names_no_base_is_refused_as_precondition_required(tmp_path, monkeypatch):
    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    client = _client(monkeypatch, store)
    _customized(store)
    stored_before = store.get_writing_delta()

    refused = client.put("/api/agent-config", json={"yaml": client.get("/api/agent-config").json()["yaml"]})

    assert refused.status_code == 428
    assert store.get_writing_delta() == stored_before


# --- S4: validate refuses exactly what save refuses ---------------------------------------------------------------

def test_validate_refuses_an_unknown_selection_exactly_when_save_refuses_it(tmp_path, monkeypatch):
    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    client = _client(monkeypatch, store)
    view = client.get("/api/agent-config").json()
    raw = pyyaml.safe_load(view["yaml"])
    raw["writing_model"] = {"selected": "retired-model"}
    text = pyyaml.safe_dump(raw, sort_keys=False)

    validated = client.post("/api/agent-config/validate", json={"yaml": text, "base_writing_hash": view["writing_base_hash"]}).json()
    saved = client.put("/api/agent-config", json={"yaml": text, "base_writing_hash": view["writing_base_hash"]})

    assert validated["valid"] is False
    assert validated["errors"][0]["path"] == "writing_model.selected"
    assert saved.status_code == 400
    assert store.get_agent_config()[0]["writing_model"]["selected"] == "antigravity-helium"


def test_validate_accepts_a_saved_selection_that_falls_back_exactly_when_save_accepts_it(tmp_path, monkeypatch):
    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    store.save_agent_config({"writing_model": {"selected": "opencode-go-deepseek", "effort": "high"}})
    _deploy(monkeypatch, lambda changed: changed["models"].__setitem__(
        "writing", [row for row in changed["models"]["writing"] if row["id"] != "opencode-go-deepseek"]))
    client = _client(monkeypatch, store)
    view = client.get("/api/agent-config").json()
    raw = pyyaml.safe_load(view["yaml"])
    raw["writing_model"] = {"selected": "opencode-go-deepseek", "effort": "high"}
    text = pyyaml.safe_dump(raw, sort_keys=False)
    base = view["writing_base_hash"]

    assert client.post("/api/agent-config/validate", json={"yaml": text, "base_writing_hash": base}).json() == {"valid": True, "errors": []}
    saved = client.put("/api/agent-config", json={"yaml": text, "base_writing_hash": base})

    assert saved.status_code == 200
    assert saved.json()["document"]["writing_model"]["selected"] == "antigravity-helium"
    assert store.get_saved_writing_model() == {"selected": "opencode-go-deepseek", "effort": "high"}


def test_validate_refuses_a_raw_delta_that_hides_the_built_in_default_exactly_when_save_refuses_it(tmp_path, monkeypatch):
    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    client = _client(monkeypatch, store)
    view = client.get("/api/agent-config").json()
    raw = pyyaml.safe_load(view["yaml"])
    raw["models"]["writing"]["hidden"] = ["antigravity-helium"]
    text = pyyaml.safe_dump(raw, sort_keys=False)
    base = view["writing_base_hash"]

    validated = client.post("/api/agent-config/validate", json={"yaml": text, "base_writing_hash": base}).json()
    saved = client.put("/api/agent-config", json={"yaml": text, "base_writing_hash": base})

    assert validated["valid"] is False
    assert "cannot be removed" in validated["errors"][0]["message"]
    assert saved.status_code == 400
    assert store.get_writing_delta()["hidden"] == []


def _models_refusal(message: str) -> dict:
    """The validation result for a Writing Model catalog refusal, as validate reports it (#936)."""
    return {"valid": False, "errors": [{"section": "models", "path": "models.writing", "message": message}]}


def test_validate_refuses_a_full_catalog_without_or_with_a_stale_base_exactly_when_save_refuses_it(tmp_path, monkeypatch):
    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    client = _client(monkeypatch, store)
    view = _view(client)
    text = pyyaml.safe_dump(view["document"], sort_keys=False)

    assert client.post("/api/agent-config/validate", json={"yaml": text, "base_writing_hash": view["base"]}).json() == {
        "valid": True, "errors": [],
    }
    no_base = client.post("/api/agent-config/validate", json={"yaml": text}).json()
    no_base_save = client.put("/api/agent-config", json={"yaml": text})
    assert no_base_save.status_code == 428
    assert no_base == _models_refusal(no_base_save.json()["detail"])

    _save_writing(store, [row for row in load_default()["models"]["writing"] if row["id"] != "codex-luna"])
    stale = client.post("/api/agent-config/validate", json={"yaml": text, "base_writing_hash": view["base"]}).json()
    stale_save = client.put("/api/agent-config", json={"yaml": text, "base_writing_hash": view["base"]})
    assert stale_save.status_code == 409
    assert stale == _models_refusal(stale_save.json()["detail"])
    assert store.get_writing_delta()["hidden"] == ["codex-luna"]


# --- S2: a stored addition that a new built-in entry matches is reported until the table saves it -----------------

def test_an_addition_that_a_new_built_in_entry_matches_is_reported_until_the_table_saves_it(tmp_path, monkeypatch):
    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    addition = {**_entry("codex-luna"), "id": "codex-next", "model": "custom-next", "label": "My next"}
    _save_writing(store, [*load_default()["models"]["writing"], addition])
    client = _client(monkeypatch, store)
    _deploy(monkeypatch, lambda changed: changed["models"]["writing"].append(_newcomer()))

    shown = client.get("/api/agent-config").json()
    assert shown["writing_shadowed_additions"] == ["codex-next"]
    # Until the table saves it, the addition replaces the built-in entry as an override.
    assert [row for row in shown["document"]["models"]["writing"] if row["id"] == "codex-next"][0]["label"] == "My next"

    saved = client.put("/api/agent-config", json={
        "sections": {"models": shown["document"]["models"]}, "base_writing_hash": shown["writing_base_hash"],
    })

    assert saved.status_code == 200
    assert saved.json()["writing_shadowed_additions"] == []
    delta = store.get_writing_delta()
    assert [row["id"] for row in delta["overrides"]] == ["codex-next"]
    assert delta["additions"] == []


def test_the_base_hash_covers_the_built_in_catalog_and_the_stored_delta_and_moves_on_either(tmp_path, monkeypatch):
    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    client = _client(monkeypatch, store)
    empty = {"overrides": [], "additions": [], "hidden": []}
    before = client.get("/api/agent-config").json()["writing_base_hash"]
    assert before == section_hash({"built_in": load_default()["models"]["writing"], "delta": empty})

    # A save that leaves the catalog alone keeps the base, so a stale view can still save other sections.
    store.save_agent_config({"prompts": PROMPT})
    assert client.get("/api/agent-config").json()["writing_base_hash"] == before

    _customized(store)
    after_delta = client.get("/api/agent-config").json()["writing_base_hash"]
    assert after_delta != before
    assert after_delta == section_hash({"built_in": load_default()["models"]["writing"], "delta": store.get_writing_delta()})

    _deploy(monkeypatch, lambda changed: changed["models"]["writing"].append(_newcomer()))
    after_deploy = client.get("/api/agent-config").json()["writing_base_hash"]
    assert after_deploy not in {before, after_delta}
    assert after_deploy == section_hash({"built_in": _state.load_default()["models"]["writing"], "delta": store.get_writing_delta()})


# --- A replace that omits models keeps the stored catalog (#919) -----------------------------------------------------

def test_a_replace_that_omits_models_keeps_the_stored_catalog_and_applies_the_named_prompts(tmp_path, monkeypatch):
    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    _customized(store)
    client = _client(monkeypatch, store)
    before = client.get("/api/agent-config").json()
    delta = store.get_writing_delta()

    saved = client.put("/api/agent-config", json={"sections": {"prompts": PROMPT}, "replace": True})

    assert saved.status_code == 200
    assert store.get_writing_delta() == delta
    assert saved.json()["document"]["models"] == before["document"]["models"]
    assert saved.json()["document"]["prompts"] == PROMPT


def test_a_replace_that_omits_models_still_resets_the_other_unnamed_sections(tmp_path, monkeypatch):
    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    store.save_agent_config({"prompts": {"issue_improvement_prompt": "Stored prompt"}})
    _customized(store)
    client = _client(monkeypatch, store)

    saved = client.put("/api/agent-config", json={
        "sections": {"writing_model": {"selected": "antigravity-helium"}}, "replace": True,
    })

    assert saved.status_code == 200
    assert saved.json()["document"]["prompts"] == load_default()["prompts"]


def _stored_models(store) -> CustomizedSection:
    with store._tx(read_only=True) as conn:
        return store._db_get_singleton(conn, "agent_config", AgentConfigRecord).sections["models"]


def test_a_replace_that_omits_models_keeps_the_stored_models_record_exactly_as_saved(tmp_path):
    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    builder = load_default()["models"]["builder"]
    # A Builder record saved before the schema gained a field: the replace keeps it as saved, without re-deriving its hash.
    older = {key: value for key, value in builder[0].items() if key != "default_thought_level"}
    record = CustomizedSection(content={"builder": [older, *builder[1:]]}, default_hash="old", saved_at="2026-01-01T00:00:00Z")
    with store._tx() as conn:
        store._db_put_singleton(conn, "agent_config", AgentConfigRecord(
            migrated=True, entry_deltas_migrated=True, sections={"models": record},
        ))
    before = _stored_models(store)

    store.save_agent_config({"prompts": PROMPT}, replace=True)

    assert _stored_models(store) == before


def test_a_replace_that_names_models_still_needs_the_base_hash_and_applies_the_catalog(tmp_path, monkeypatch):
    store = FactoryStateStore(db_path=tmp_path / "factory.db")
    client = _client(monkeypatch, store)
    view = _view(client)
    models = {
        "builder": view["document"]["models"]["builder"],
        "writing": [row for row in view["document"]["models"]["writing"] if row["id"] != "codex-luna"],
    }

    refused = client.put("/api/agent-config", json={"sections": {"models": models}, "replace": True})

    assert refused.status_code == 428
    assert store.get_writing_delta() == {"overrides": [], "additions": [], "hidden": []}

    saved = client.put("/api/agent-config", json={
        "sections": {"models": models}, "replace": True, "base_writing_hash": view["base"],
    })

    assert saved.status_code == 200
    assert store.get_writing_delta() == {"overrides": [], "additions": [], "hidden": ["codex-luna"]}
