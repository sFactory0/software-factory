"""Import rules of ADR 0132 decision 3: preview statuses, replace-not-merge, skipped fields, and warnings."""

import pytest

from sandbox.agent_config._core import load_default
from sandbox.host_config import HostConfig, _state
from sandbox.settings_transfer import InvalidFile
from st_support import CREDENTIAL, catalog, document

pytestmark = pytest.mark.slow_sandbox


HOST = "host_settings"
FACTORY = "factory_settings"
ORCHESTRATION = "orchestration_spec"
QUOTA = "quota_refresher"
NOT_IN_CATALOG = "Connect GitHub and refresh the Repository Catalog, then import again."


def section(result, name):
    return next(item for item in result["sections"] if item["id"] == name)


def skipped(plan):
    return {item["field"]: item["reason"] for item in plan["skipped"]}


# --- Host defaults -----------------------------------------------------------------------------------------------


def test_host_section_is_new_then_unchanged_once_applied(target, make_transfer):
    file = document(host_settings={"git_name": "Ada", "timezone": "Europe/Berlin"})
    assert section(make_transfer(target).preview(file), HOST)["status"] == "new"
    applied = make_transfer(target).apply(file, [HOST])
    assert section(applied, HOST)["outcome"] == "applied"
    assert HostConfig(target).resolve("git_name") == "Ada"
    assert section(make_transfer(target).preview(file), HOST)["status"] == "unchanged"
    assert section(make_transfer(target).apply(file, [HOST]), HOST)["outcome"] == "unchanged"


def test_host_section_is_changed_when_a_value_differs(target, make_transfer):
    HostConfig(target).save("git_name", "Old")
    plan = section(make_transfer(target).preview(document(host_settings={"git_name": "New"})), HOST)
    assert plan["status"] == "changed"
    assert plan["fields"] == [{"key": "git_name", "label": "Git name", "current": "Old", "incoming": "New", "change": "changed"}]


def test_a_section_replaces_and_never_merges(target, make_transfer, monkeypatch):
    config = HostConfig(target)
    config.save("git_name", "Old")
    config.save("timezone", "Asia/Tokyo")
    make_transfer(target).apply(document(host_settings={"git_name": "New"}), [HOST])
    assert config.resolve("git_name") == "New"
    assert config.resolve("timezone") is None
    # A cleared setting is not imported again from the environment on the next read.
    assert HostConfig(target, environ={"DEFAULT_TIMEZONE": "UTC"}).resolve("timezone") is None


def test_an_invalid_field_is_skipped_with_its_reason_and_the_rest_is_applied(target, make_transfer):
    HostConfig(target).save("git_email", "keep@example.com")
    file = document(host_settings={"git_name": "Ada", "git_email": "not-an-email", "timezone": "Mars/Base"})
    plan = section(make_transfer(target).preview(file), HOST)
    assert set(skipped(plan)) == {"Git email", "Timezone"}
    assert "email address" in skipped(plan)["Git email"]
    result = section(make_transfer(target).apply(file, [HOST]), HOST)
    assert result["outcome"] == "applied"
    config = HostConfig(target)
    assert config.resolve("git_name") == "Ada"
    assert config.resolve("git_email") == "keep@example.com"  # a skipped field keeps this host's value
    assert config.resolve("timezone") is None


def test_unknown_and_credential_keys_in_a_file_are_skipped_and_never_stored(target, make_transfer):
    file = document(host_settings={"git_name": "Ada", "test_token": CREDENTIAL, "from_the_future": "x"})
    plan = section(make_transfer(target).apply(file, [HOST]), HOST)
    reasons = skipped(plan)
    assert reasons["Test token"] == "Credentials are never imported."
    assert "from_the_future" in reasons
    assert HostConfig(target).resolve("test_token") is None
    assert CREDENTIAL not in str(plan)


def test_a_non_text_value_is_skipped(target, make_transfer):
    plan = section(make_transfer(target).preview(document(host_settings={"git_name": 7})), HOST)
    assert skipped(plan) == {"Git name": "The value must be text."}


def test_import_never_reads_or_writes_the_credentials_record(target, make_transfer, monkeypatch):
    HostConfig(target).save("test_token", CREDENTIAL)
    touched = []
    original_get, original_put = target._db_get_singleton, target._db_put_singleton
    monkeypatch.setattr(target, "_db_get_singleton", lambda conn, name, model: touched.append(name) or original_get(conn, name, model))
    monkeypatch.setattr(target, "_db_put_singleton", lambda conn, name, model, **kw: touched.append(name) or original_put(conn, name, model, **kw))
    file = document(host_settings={"git_name": "Ada", "test_token": "x"}, factory_settings={"writing_model": "codex-luna"},
                    quota_refresher={"interval_minutes": 60})
    make_transfer(target).preview(file)
    make_transfer(target).apply(file, [HOST, FACTORY, ORCHESTRATION, QUOTA])
    assert _state.CREDENTIALS_RECORD not in touched
    assert HostConfig(target).resolve("test_token") == CREDENTIAL


def test_a_section_that_fails_changes_nothing_and_does_not_stop_the_others(target, make_transfer, monkeypatch):
    original = target._db_put_singleton

    def fail_for_host(conn, name, model, **kw):
        if name == _state.SETTINGS_RECORD and "git_name" in getattr(model, "entries", {}):  # the import's write, not seeding
            raise RuntimeError("disk full")
        return original(conn, name, model, **kw)

    monkeypatch.setattr(target, "_db_put_singleton", fail_for_host)
    file = document(host_settings={"git_name": "Ada", "timezone": "UTC"}, quota_refresher={"interval_minutes": 60})
    result = make_transfer(target).apply(file, [HOST, QUOTA])
    assert section(result, HOST)["outcome"] == "failed" and section(result, QUOTA)["outcome"] == "applied"
    assert HostConfig(target).resolve("git_name") is None and HostConfig(target).resolve("timezone") is None
    assert target.get_quota_state().policy.interval_minutes == 60


# --- Factory settings --------------------------------------------------------------------------------------------


def test_default_repository_outside_the_catalog_is_skipped_telling_the_operator_what_to_do(target, make_transfer):
    target.save_factory_settings("antigravity-helium", "acme/keep", None, None)
    catalog(target, "acme/keep")
    file = document(factory_settings={"writing_model": "codex-luna", "default_repository": "other/elsewhere"})
    plan = section(make_transfer(target).apply(file, [FACTORY, ORCHESTRATION]), FACTORY)
    assert NOT_IN_CATALOG in skipped(plan)["Default Repository"]
    saved = target.get_factory_settings()
    assert target.get_agent_config()[0]["writing_model"]["selected"] == "codex-luna"
    assert saved.default_repository == "acme/keep"


def test_default_repository_inside_the_catalog_is_applied_with_the_catalogs_spelling(target, make_transfer):
    catalog(target, "acme/App")
    plan = section(make_transfer(target).apply(document(factory_settings={"default_repository": "ACME/app"}), [FACTORY]), FACTORY)
    assert plan["skipped"] == [] and plan["outcome"] == "applied"
    assert target.get_factory_settings().default_repository == "acme/App"


def test_an_empty_catalog_gives_the_same_guidance(target, make_transfer):
    plan = section(make_transfer(target).preview(document(factory_settings={"default_repository": "acme/app"})), FACTORY)
    assert NOT_IN_CATALOG in skipped(plan)["Default Repository"]


def test_an_unsaved_default_repository_resets_the_target_to_never_configured(target, make_transfer):
    target.save_factory_settings("antigravity-helium", None, None, None)
    make_transfer(target).apply(document(factory_settings={"writing_model": "antigravity-helium"}), [FACTORY])
    assert target.get_factory_settings().default_repository_set is False


def test_writing_model_without_a_sign_in_is_applied_with_a_warning(target, make_transfer, monkeypatch):
    monkeypatch.delenv("CODEX_PROFILE_VOLUME_PREFIX", raising=False)
    plan = section(make_transfer(target).apply(document(factory_settings={"writing_model": "codex-luna"}), [ORCHESTRATION]), ORCHESTRATION)
    assert plan["outcome"] == "applied" and plan["skipped"] == []
    assert len(plan["warnings"]) == 1 and "Codex" in plan["warnings"][0]
    assert target.get_agent_config()[0]["writing_model"]["selected"] == "codex-luna"


def test_an_unknown_writing_model_is_skipped_and_the_current_one_stays(target, make_transfer):
    target.save_factory_settings("codex-luna", None, None, None)
    plan = section(make_transfer(target).apply(document(factory_settings={"writing_model": "retired-model"}), [ORCHESTRATION]), ORCHESTRATION)
    assert "Writing Model" in skipped(plan)
    assert target.get_agent_config()[0]["writing_model"]["selected"] == "codex-luna"


@pytest.mark.parametrize("schema_version", [1, 3])
def test_an_import_that_carries_the_retired_template_succeeds_and_ignores_it(target, make_transfer, schema_version):
    catalog(target, "acme/app")
    file = {**document(factory_settings={
        "default_repository": "acme/app", "work_on_issues_template": "Retired {{issues}}",
    }), "schema_version": schema_version}
    plan = section(make_transfer(target).preview(file), FACTORY)
    assert plan["skipped"] == [] and "work_on_issues_template" not in str(plan)
    result = section(make_transfer(target).apply(file, [FACTORY]), FACTORY)
    assert result["outcome"] == "applied" and result["skipped"] == []
    assert target.get_factory_settings().default_repository == "acme/app"
    assert "work_on_issues_template" not in target.get_factory_settings().model_dump()
    assert "work_on_issues_template" not in target.get_agent_config()[0]["prompts"]


def test_prompts_keep_the_current_value_when_an_invalid_one_is_skipped(target, make_transfer):
    target.save_factory_settings("codex-luna", None, "Custom prompt")
    file = document(factory_settings={"writing_model": "codex-luna", "work_on_issues_template": "Retired {{issues}}", "issue_improvement_prompt": "  "})
    plan = section(make_transfer(target).apply(file, [ORCHESTRATION]), ORCHESTRATION)
    assert "Prompts" in skipped(plan)
    assert "improvement_prompt" in skipped(plan)["Prompts"]
    assert target.get_agent_config()[0]["prompts"] == {"issue_improvement_prompt": "Custom prompt"}


def test_factory_section_statuses(target, make_transfer):
    file = document(factory_settings={"default_repository": None})
    assert section(make_transfer(target).preview(file), FACTORY)["status"] == "new"
    make_transfer(target).apply(file, [FACTORY])
    assert section(make_transfer(target).preview(file), FACTORY)["status"] == "unchanged"
    catalog(target, "acme/example")
    changed = document(factory_settings={"default_repository": "acme/example"})
    assert section(make_transfer(target).preview(changed), FACTORY)["status"] == "changed"


def test_customized_spec_round_trips_and_reports_status(target, make_transfer):
    from sandbox.agent_config._core import load_default

    spec = load_default()
    spec["writing_model"] = {"selected": "codex-luna"}
    file = {
        "kind": "software-factory-settings-export", "schema_version": 2,
        "sections": {ORCHESTRATION: {"customized": {"writing_model": spec["writing_model"]},
                                     "following": [name for name in spec if name != "writing_model"]}},
    }
    assert section(make_transfer(target).preview(file), ORCHESTRATION)["status"] == "new"
    make_transfer(target).apply(file, [ORCHESTRATION])
    assert target.get_agent_config()[0]["writing_model"] == spec["writing_model"]
    assert section(make_transfer(target).preview(file), ORCHESTRATION)["status"] == "unchanged"


def test_a_literal_secret_in_the_spec_is_skipped_without_echoing_it(target, make_transfer):
    from copy import deepcopy
    from sandbox.agent_config._core import load_default

    token = "secret-value-never-exported"
    opencode = deepcopy(load_default()["opencode"])
    opencode["settings"]["mcp"]["context7"]["headers"]["CONTEXT7_API_KEY"] = token
    file = {
        "kind": "software-factory-settings-export", "schema_version": 2,
        "sections": {ORCHESTRATION: {"customized": {"opencode": opencode},
                                     "following": [name for name in load_default() if name != "opencode"]}},
    }

    preview = section(make_transfer(target).preview(file), ORCHESTRATION)
    assert "OpenCode" in skipped(preview)
    assert token not in str(preview)
    applied = section(make_transfer(target).apply(file, [ORCHESTRATION]), ORCHESTRATION)
    assert "OpenCode" in skipped(applied)
    assert token not in str(applied)
    assert target.get_agent_config()[0]["opencode"] != opencode


# --- Writing Model catalog: a version 3 file carries full copies (ADR 0235 decision 4) ----------------------------


def _v3_spec(writing: list) -> dict:
    default = load_default()
    return {"kind": "software-factory-settings-export", "schema_version": 3, "sections": {ORCHESTRATION: {
        "customized": {"models": {"writing": writing}},
        "following": [name for name in default if name != "models"],
    }}}


@pytest.mark.parametrize("missing", [["codex-luna"], ["claude-haiku", "opencode-go-deepseek"]])
def test_a_version_3_import_lets_built_in_entries_it_lacks_follow_the_default(target, make_transfer, missing):
    default = load_default()
    target.save_agent_config({"models": {"writing": [
        {**default["models"]["writing"][0], "label": "Mine"}, *default["models"]["writing"][1:],
    ]}})
    incoming = [row for row in default["models"]["writing"] if row["id"] not in missing]

    result = section(make_transfer(target).apply(_v3_spec(incoming), [ORCHESTRATION]), ORCHESTRATION)

    assert result["outcome"] == "applied"
    assert target.get_agent_config()[0]["models"]["writing"] == default["models"]["writing"]


@pytest.mark.parametrize("missing", ["codex-luna", "opencode-go-deepseek"])
def test_a_version_3_import_never_hides_a_built_in_entry_the_file_lacks(target, make_transfer, missing):
    default = load_default()
    incoming = [row for row in default["models"]["writing"] if row["id"] != missing]

    make_transfer(target).apply(_v3_spec(incoming), [ORCHESTRATION])

    assert missing in [row["id"] for row in target.get_agent_config()[0]["models"]["writing"]]
    assert make_transfer(target).export()["sections"][ORCHESTRATION]["writing_delta"]["hidden"] == []


def test_a_version_3_catalog_copy_that_does_not_validate_is_skipped_and_never_fatal(target, make_transfer):
    plan = section(make_transfer(target).preview(_v3_spec([{"id": "broken"}])), ORCHESTRATION)

    assert "Models" in skipped(plan)
    assert plan["status"] == "unchanged"


@pytest.mark.parametrize("models", [
    "garbage",
    [],
    None,
    {"builder": []},
    {"writing": "not-a-list"},
    {"writing": None},
])
def test_a_malformed_version_3_models_shape_is_skipped_and_keeps_the_target_delta(target, make_transfer, models):
    default = load_default()
    target.save_agent_config({"models": {"writing": [
        row for row in default["models"]["writing"] if row["id"] != "codex-luna"
    ]}})
    before = target.get_writing_delta()
    assert before["hidden"] == ["codex-luna"]
    file = {"kind": "software-factory-settings-export", "schema_version": 3, "sections": {ORCHESTRATION: {
        "customized": {"models": models},
        "following": [name for name in default if name != "models"],
    }}}

    plan = section(make_transfer(target).preview(file), ORCHESTRATION)
    assert "Models" in skipped(plan)
    assert plan["status"] == "unchanged"

    result = section(make_transfer(target).apply(file, [ORCHESTRATION]), ORCHESTRATION)
    assert result["outcome"] == "unchanged"
    assert "Models" in skipped(result)
    assert target.get_writing_delta() == before
    assert [row["id"] for row in target.get_agent_config()[0]["models"]["writing"]] == [
        row["id"] for row in default["models"]["writing"] if row["id"] != "codex-luna"
    ]


def test_an_import_cannot_hide_the_built_in_default_writing_model(target, make_transfer):
    default = load_default()
    spec = {"customized": {}, "following": [name for name in default if name != "models"], "writing_delta": {
        "overrides": [], "additions": [], "hidden": [default["writing_model"]["selected"]],
    }}
    file = {"kind": "software-factory-settings-export", "schema_version": 5, "sections": {ORCHESTRATION: spec}}

    plan = section(make_transfer(target).apply(file, [ORCHESTRATION]), ORCHESTRATION)

    assert plan["outcome"] == "unchanged"
    assert "Built-in Default Writing Model cannot be removed" in skipped(plan)["Models"]
    assert target.get_agent_config()[0]["models"] == default["models"]


# --- Quota Refresher ---------------------------------------------------------------------------------------------

POLICY = {"ping": {"codex": False, "claude": True, "antigravity": True, "opencode": True}, "interval_minutes": 60,
          "no_ping": {"enabled": True, "start": "01:00", "end": "05:00", "timezone": "Europe/Berlin"}}


def test_importing_the_quota_policy_adds_one_imported_settings_entry(target, make_transfer):
    file = document(quota_refresher=POLICY)
    assert section(make_transfer(target).preview(file), QUOTA)["status"] == "new"
    make_transfer(target).apply(file, [QUOTA])
    state = target.get_quota_state()
    assert state.policy.interval_minutes == 60 and state.policy.ping.codex is False
    assert state.policy.no_ping.timezone == "Europe/Berlin"
    assert [change.summary.split(":")[0] for change in state.settings_history] == ["Imported settings"]
    # Applying it again changes nothing, so it adds no entry.
    assert section(make_transfer(target).apply(file, [QUOTA]), QUOTA)["outcome"] == "unchanged"
    assert len(target.get_quota_state().settings_history) == 1


def test_quota_policy_fields_that_cannot_validate_are_skipped_individually(target, make_transfer):
    file = document(quota_refresher={**POLICY, "interval_minutes": 7, "no_ping": {**POLICY["no_ping"], "timezone": "Mars/Base"}})
    plan = section(make_transfer(target).apply(file, [QUOTA]), QUOTA)
    assert set(skipped(plan)) == {"Ping Interval", "No-ping Period"}
    policy = target.get_quota_state().policy
    assert policy.interval_minutes == 30 and policy.no_ping.timezone == "Asia/Kolkata"  # this host's values stay
    assert policy.ping.codex is False  # the valid part was applied


def test_a_provider_this_factory_lacks_is_skipped(target, make_transfer):
    file = document(quota_refresher={**POLICY, "ping": {**POLICY["ping"], "gemini": True}})
    assert "Ping Setting gemini" in skipped(section(make_transfer(target).preview(file), QUOTA))


def test_quota_statuses_changed(target, make_transfer):
    make_transfer(target).apply(document(quota_refresher=POLICY), [QUOTA])
    assert section(make_transfer(target).preview(document(quota_refresher={**POLICY, "interval_minutes": 90})), QUOTA)["status"] == "changed"


# --- The file ----------------------------------------------------------------------------------------------------


def test_only_selected_sections_are_applied(target, make_transfer):
    file = document(host_settings={"git_name": "Ada"}, quota_refresher=POLICY)
    result = make_transfer(target).apply(file, [QUOTA])
    assert [item["id"] for item in result["sections"]] == [QUOTA]
    assert HostConfig(target).resolve("git_name") is None


def test_selecting_nothing_or_an_absent_section_is_refused(target, make_transfer):
    file = document(host_settings={"git_name": "Ada"})
    for selected in ([], ["nope"], [QUOTA]):
        with pytest.raises(InvalidFile):
            make_transfer(target).apply(file, selected)


def test_a_newer_schema_version_is_refused_with_a_clear_message(target, make_transfer):
    file = {**document(), "schema_version": 99}
    with pytest.raises(InvalidFile, match="schema version 99.*up to version 5.*Update this Factory"):
        make_transfer(target).preview(file)
    with pytest.raises(InvalidFile):
        make_transfer(target).apply(file, [HOST])


def test_an_older_schema_version_is_migrated(target, make_transfer, monkeypatch):
    monkeypatch.setattr("sandbox.settings_transfer._format.SCHEMA_VERSION", 3)
    monkeypatch.setitem(
        __import__("sandbox.settings_transfer._format", fromlist=["MIGRATIONS"]).MIGRATIONS, 1,
        lambda doc: {**doc, "schema_version": 2, "sections": {HOST: {"git_name": doc["sections"]["name"]}}},
    )
    monkeypatch.setitem(
        __import__("sandbox.settings_transfer._format", fromlist=["MIGRATIONS"]).MIGRATIONS, 2,
        lambda doc: {**doc, "schema_version": 3},
    )
    old = {**document(name="Ada"), "schema_version": 1}
    assert section(make_transfer(target).apply(old, [HOST]), HOST)["outcome"] == "applied"
    assert HostConfig(target).resolve("git_name") == "Ada"


@pytest.mark.parametrize("bad", [None, [], "text", {}, {"kind": "software-factory-settings-export"},
                                 {"kind": "other", "schema_version": 1, "sections": {}},
                                 {"kind": "software-factory-settings-export", "schema_version": "1", "sections": {}},
                                 {"kind": "software-factory-settings-export", "schema_version": 1, "sections": []}])
def test_a_file_that_is_not_a_settings_export_is_refused(target, make_transfer, bad):
    with pytest.raises(InvalidFile):
        make_transfer(target).preview(bad)


def test_a_section_that_is_not_an_object_is_refused_and_unknown_sections_are_ignored(target, make_transfer):
    with pytest.raises(InvalidFile):
        make_transfer(target).preview(document(host_settings=["x"]))
    preview = make_transfer(target).preview(document(host_settings={}, future_section={"a": 1}))
    assert preview["ignored_sections"] == ["future_section"]


def test_export_from_one_host_imports_cleanly_on_another(store, target, make_transfer):
    config = HostConfig(store)
    config.save("git_name", "Ada")
    store.save_factory_settings("codex-luna", None, "Tighten the wording.")
    make_transfer(store).apply(document(quota_refresher=POLICY), [QUOTA])
    exported = make_transfer(store).export()
    result = make_transfer(target).apply(exported, ["host_settings", "factory_settings", "orchestration_spec", "quota_refresher"])
    assert [item["outcome"] for item in result["sections"]] == ["applied"] * 4
    assert all(item["skipped"] == [] for item in result["sections"])
    assert make_transfer(target).export()["sections"] == exported["sections"]
