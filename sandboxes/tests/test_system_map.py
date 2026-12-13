"""Keep the System Map's six YAML files pointing at real code, docs, ADRs and glossary terms.

Each negative case copies a valid synthetic repository into tmp_path and breaks one rule, then asserts
the rule that fired. The last test checks the repository's own system-map/.
"""

from pathlib import Path

import pytest

from system_map_validator import build_tree, check_system_map, drop_entry, find_entry, valid_model
from system_map_validator.repository import Repository, path_problem

ROOT = Path(__file__).resolve().parents[2]
REQUIRED_FIELDS = ("id", "name", "kind", "summary", "code", "docs", "adrs", "terms")
EMPTY_VALUES = {"id": "", "name": " ", "summary": "", "code": [], "docs": [], "adrs": [], "terms": []}


def rules_of(violations):
    return [violation.rule for violation in violations]


# Checks 1-4: file set, sections, entry fields, kinds, identifiers.


def test_valid_synthetic_map_passes_every_rule(tmp_path):
    """The baseline passes, so every negative case below fails for its own reason only."""
    assert check_system_map(build_tree(tmp_path)) == []


def test_missing_section_file_is_reported(tmp_path):
    """A deleted section file must fail loudly; otherwise a whole surface silently leaves the map."""
    tree = build_tree(tmp_path)
    (tree / "system-map/registries.yaml").unlink()
    assert rules_of(check_system_map(tree)) == ["file-missing"]


def test_unexpected_yaml_file_in_system_map_is_reported(tmp_path):
    """An extra YAML file holds entries that no section check reads."""
    tree = build_tree(tmp_path)
    (tree / "system-map/legacy.yaml").write_text("section: legacy\nentries: []\n", encoding="utf-8")
    assert rules_of(check_system_map(tree)) == ["file-unexpected"]


def test_yaml_file_that_does_not_parse_is_reported(tmp_path):
    tree = build_tree(tmp_path)
    (tree / "system-map/auth.yaml").write_text("section: auth\nentries: [\n", encoding="utf-8")
    assert rules_of(check_system_map(tree)) == ["file-parse"]


def test_section_must_equal_the_file_stem(tmp_path):
    model = valid_model()
    model["auth"]["section"] = "ui"
    assert rules_of(check_system_map(build_tree(tmp_path, model))) == ["section"]


def test_file_without_entries_is_reported(tmp_path):
    model = valid_model()
    model["auth"]["entries"] = []
    assert rules_of(check_system_map(build_tree(tmp_path, model))) == ["entries"]


def test_top_level_field_other_than_section_and_entries_is_reported(tmp_path):
    """A stray top-level key is where a new field would silently hide from every entry rule."""
    model = valid_model()
    model["ui"]["owner"] = "docs"
    assert rules_of(check_system_map(build_tree(tmp_path, model))) == ["file-unknown-field"]


def test_entry_that_is_not_a_mapping_is_reported(tmp_path):
    model = valid_model()
    model["registries"]["entries"].append("factory recipe list")
    assert rules_of(check_system_map(build_tree(tmp_path, model))) == ["entry-shape"]


@pytest.mark.parametrize("field", REQUIRED_FIELDS)
def test_entry_missing_a_required_field_is_reported(tmp_path, field):
    model = valid_model()
    del find_entry(model, "factory-state-sqlite")[field]
    assert rules_of(check_system_map(build_tree(tmp_path, model))) == ["field-missing"]


@pytest.mark.parametrize(("field", "empty"), EMPTY_VALUES.items())
def test_entry_with_an_empty_required_field_is_reported(tmp_path, field, empty):
    model = valid_model()
    find_entry(model, "factory-state-sqlite")[field] = empty
    assert rules_of(check_system_map(build_tree(tmp_path, model))) == ["field-empty"]


def test_unknown_entry_field_is_reported(tmp_path):
    model = valid_model()
    find_entry(model, "factory-state-sqlite")["owner"] = "platform"
    assert rules_of(check_system_map(build_tree(tmp_path, model))) == ["field-unknown"]


def test_scalar_field_given_as_a_list_is_reported(tmp_path):
    model = valid_model()
    find_entry(model, "factory-state-sqlite")["name"] = ["Factory", "state database"]
    assert rules_of(check_system_map(build_tree(tmp_path, model))) == ["field-type"]


def test_kind_from_another_section_is_reported(tmp_path):
    """Each section owns its kind list: a ui entry may not borrow an entry-points kind."""
    model = valid_model()
    find_entry(model, "factory-dashboard-components")["kind"] = "http-api"
    assert rules_of(check_system_map(build_tree(tmp_path, model))) == ["kind"]


def test_commands_on_a_non_cli_entry_are_reported(tmp_path):
    model = valid_model()
    find_entry(model, "factory-backend-api")["commands"] = ["modal-sandbox"]
    assert rules_of(check_system_map(build_tree(tmp_path, model))) == ["commands"]


def test_id_declared_by_two_entries_in_different_files_is_reported(tmp_path):
    model = valid_model()
    find_entry(model, "factory-recipe-registry")["id"] = "factory-state-sqlite"
    assert rules_of(check_system_map(build_tree(tmp_path, model))) == ["id-duplicate"]


def test_related_id_that_no_entry_declares_is_reported(tmp_path):
    model = valid_model()
    find_entry(model, "factory-state-sqlite")["related"] = ["factory-backend-apii"]
    assert rules_of(check_system_map(build_tree(tmp_path, model))) == ["related"]


# Checks 5-9: code and docs paths, ADR numbers, glossary terms, retired synonyms, amendments.


def test_code_path_with_a_glob_is_reported(tmp_path):
    model = valid_model()
    find_entry(model, "modal-sandbox-runtime")["code"] = ["sandboxes/sandbox/*.py"]
    assert rules_of(check_system_map(build_tree(tmp_path, model))) == ["path-glob"]


def test_code_path_outside_the_repository_is_reported(tmp_path):
    model = valid_model()
    find_entry(model, "modal-sandbox-runtime")["code"] = ["../sandboxes/sandbox/cli.py"]
    assert rules_of(check_system_map(build_tree(tmp_path, model))) == ["path-outside"]


def test_code_path_that_does_not_exist_is_reported(tmp_path):
    model = valid_model()
    find_entry(model, "modal-sandbox-runtime")["code"] = ["sandboxes/sandbox/removed.py"]
    assert rules_of(check_system_map(build_tree(tmp_path, model))) == ["path-missing"]


def test_docs_path_that_is_not_markdown_is_reported(tmp_path):
    model = valid_model()
    find_entry(model, "modal-sandbox-runtime")["docs"] = ["docs/guides/cli.html"]
    assert rules_of(check_system_map(build_tree(tmp_path, model))) == ["docs-suffix"]


def test_docs_path_that_does_not_exist_is_reported(tmp_path):
    model = valid_model()
    find_entry(model, "modal-sandbox-runtime")["docs"] = ["docs/guides/removed.md"]
    assert rules_of(check_system_map(build_tree(tmp_path, model))) == ["path-missing"]


def test_unquoted_adr_number_is_rejected_because_yaml_reads_it_as_an_integer(tmp_path):
    """Unquoted 0010 is octal 8 to YAML, so the citation would point at no ADR at all."""
    tree = build_tree(tmp_path)
    path = tree / "system-map/storage.yaml"
    path.write_text(path.read_text(encoding="utf-8").replace("'0010'", "0010"), encoding="utf-8")
    assert rules_of(check_system_map(tree)) == ["adr-format"]


def test_adr_number_with_fewer_than_four_digits_is_reported(tmp_path):
    model = valid_model()
    find_entry(model, "factory-state-sqlite")["adrs"] = ["10"]
    assert rules_of(check_system_map(build_tree(tmp_path, model))) == ["adr-format"]


def test_adr_number_without_a_matching_file_is_reported(tmp_path):
    model = valid_model()
    find_entry(model, "factory-state-sqlite")["adrs"] = ["0999"]
    assert rules_of(check_system_map(build_tree(tmp_path, model))) == ["adr-missing"]


def test_term_that_no_glossary_defines_is_reported(tmp_path):
    model = valid_model()
    find_entry(model, "factory-state-sqlite")["terms"] = ["Factory Kiosk"]
    assert rules_of(check_system_map(build_tree(tmp_path, model))) == ["term"]


def test_term_defined_only_in_resource_plane_glossary_is_accepted(tmp_path):
    """Resource Plane terms are defined in resource-plane/GLOSSARY.md, which the term check must read too."""
    tree = build_tree(tmp_path)
    assert "**Resource Plane**:" not in (tree / "GLOSSARY.md").read_text(encoding="utf-8")
    assert check_system_map(tree) == []


def test_retired_synonym_in_a_summary_is_reported(tmp_path):
    model = valid_model()
    find_entry(model, "factory-dashboard-app")["summary"] = "The Main Dashboard pages."
    assert rules_of(check_system_map(build_tree(tmp_path, model))) == ["avoided-term"]


def test_retired_synonym_in_a_name_is_reported(tmp_path):
    model = valid_model()
    find_entry(model, "deployment-dashboard-app")["name"] = "Dashboard Deployer app"
    assert rules_of(check_system_map(build_tree(tmp_path, model))) == ["avoided-term"]


def test_retired_synonym_matches_regardless_of_case(tmp_path):
    model = valid_model()
    find_entry(model, "factory-dashboard-app")["summary"] = "The MAIN DASHBOARD pages."
    assert rules_of(check_system_map(build_tree(tmp_path, model))) == ["avoided-term"]


def test_retired_synonym_does_not_match_inside_a_longer_word(tmp_path):
    """'Lock' is retired as a whole word; 'Unlocked' contains the letters but is a different word."""
    model = valid_model()
    find_entry(model, "modal-sandbox-runtime")["summary"] = "Unlocked sandboxes stay listed."
    assert check_system_map(build_tree(tmp_path, model)) == []


def test_avoid_phrase_is_matched_without_its_parenthetical_gloss(tmp_path):
    """The Deployment Backend avoid line reads 'Lock (unqualified)'; the retired phrase is 'Lock'."""
    model = valid_model()
    find_entry(model, "deployment-backend-stack")["summary"] = "Holds a Lock while it deploys."
    assert rules_of(check_system_map(build_tree(tmp_path, model))) == ["avoided-term"]


def test_avoid_line_with_commas_in_parentheses_keeps_its_phrases_whole(tmp_path):
    """The Modal Sandbox CLI avoid line holds a comma inside parentheses; 'ADR' must still be retired."""
    model = valid_model()
    find_entry(model, "modal-sandbox-cli")["summary"] = "Cites an ADR for the choice."
    assert rules_of(check_system_map(build_tree(tmp_path, model))) == ["avoided-term"]


def test_avoid_phrase_that_is_also_a_term_heading_is_not_enforced(tmp_path):
    """'Builder' is a term in its own right, so the Workspace Launcher avoid entry does not retire it."""
    model = valid_model()
    find_entry(model, "factory-dashboard-app")["summary"] = "Opens a Builder Workspace for the operator."
    assert check_system_map(build_tree(tmp_path, model)) == []


def test_retired_synonym_from_resource_plane_glossary_is_reported(tmp_path):
    model = valid_model()
    find_entry(model, "resources-dashboard-app")["terms"] = ["Resource Plane"]
    find_entry(model, "resources-dashboard-app")["summary"] = "Runs the Cluster for Resource Plane projects."
    assert rules_of(check_system_map(build_tree(tmp_path, model))) == ["avoided-term"]


def test_entry_citing_an_amended_adr_must_also_cite_the_amending_adr(tmp_path):
    """ADR 0030 is amended by ADR 0040; an entry that cites 0030 alone is out of date."""
    model = valid_model()
    find_entry(model, "modal-sandbox-runtime")["adrs"] = ["0030"]
    assert rules_of(check_system_map(build_tree(tmp_path, model))) == ["amended-by"]


def test_amendment_link_dates_are_not_read_as_adr_numbers(tmp_path):
    """ADR 0030 links its amendment as ...#amendment-2026-12-08. The year is not an ADR, so 0030 + 0040 suffice."""
    model = valid_model()
    assert find_entry(model, "modal-sandbox-runtime")["adrs"] == ["0030", "0040"]
    assert check_system_map(build_tree(tmp_path, model)) == []


def test_amended_by_phrase_is_matched_in_lower_case_mid_sentence(tmp_path):
    """ADR 0050 says 'is amended by ADR 0060' inside a sentence in lower case; it must still count."""
    model = valid_model()
    find_entry(model, "factory-backend-api")["adrs"] = ["0010", "0020", "0050"]
    assert rules_of(check_system_map(build_tree(tmp_path, model))) == ["amended-by"]


# Check 10: coverage of commands, compose files, workflows, Next.js apps, the MCP server and components.


def test_cli_command_missing_from_every_cli_entry_is_reported(tmp_path):
    model = valid_model()
    find_entry(model, "modal-sandbox-cli")["commands"] = ["modal-sandbox"]
    violations = check_system_map(build_tree(tmp_path, model))
    assert rules_of(violations) == ["coverage-command"]
    assert "create-app" in violations[0].message


def test_compose_file_named_only_by_its_folder_is_reported(tmp_path):
    """Coverage of compose files is by exact path; a stack entry for the folder does not cover the file."""
    model = valid_model()
    find_entry(model, "factory-dashboard-stack")["code"] = ["dashboard"]
    assert rules_of(check_system_map(build_tree(tmp_path, model))) == ["coverage-compose"]


def test_compose_file_without_a_compose_stack_entry_is_reported(tmp_path):
    tree = build_tree(tmp_path)
    (tree / "dashboard/docker-compose.build.yml").write_text("services: {}\n", encoding="utf-8")
    assert rules_of(check_system_map(tree)) == ["coverage-compose"]


def test_workflow_without_a_ci_workflow_entry_is_reported(tmp_path):
    tree = build_tree(tmp_path)
    (tree / ".github/workflows/release.yml").write_text("on: workflow_dispatch\n", encoding="utf-8")
    assert rules_of(check_system_map(tree)) == ["coverage-workflow"]


def test_next_app_directory_without_a_web_app_entry_is_reported(tmp_path):
    model = valid_model()
    drop_entry(model, "app-template-web")
    assert rules_of(check_system_map(build_tree(tmp_path, model))) == ["coverage-web-app"]


def test_next_app_directory_is_covered_by_an_ancestor_web_app_entry(tmp_path):
    """app-template/apps/web/base has its own next.config; the app-template/apps/web entry covers it from above."""
    assert "coverage-web-app" not in rules_of(check_system_map(build_tree(tmp_path)))


def test_mcp_server_without_an_mcp_entry_is_reported(tmp_path):
    model = valid_model()
    find_entry(model, "resource-plane-mcp")["kind"] = "worker"
    assert rules_of(check_system_map(build_tree(tmp_path, model))) == ["coverage-mcp"]


def test_mcp_server_file_must_exist_for_its_coverage_to_hold(tmp_path):
    tree = build_tree(tmp_path)
    (tree / "resource-plane/apps/web/mcp/server.ts").unlink()
    assert rules_of(check_system_map(tree)) == ["path-missing", "source-missing"]


def test_components_folder_covered_only_by_a_web_app_entry_is_reported(tmp_path):
    """Only ui entries map components. The Resource Plane web app covers the folder, but not as UI."""
    model = valid_model()
    drop_entry(model, "resources-dashboard-components")
    assert rules_of(check_system_map(build_tree(tmp_path, model))) == ["coverage-ui"]


def test_components_folder_outside_every_ui_entry_is_reported(tmp_path):
    tree = build_tree(tmp_path)
    (tree / "resource-plane/components").mkdir()
    (tree / "resource-plane/components/Shared.tsx").write_text("export {};\n", encoding="utf-8")
    assert rules_of(check_system_map(tree)) == ["coverage-ui"]


def test_missing_pyproject_is_reported(tmp_path):
    tree = build_tree(tmp_path)
    (tree / "pyproject.toml").unlink()
    assert rules_of(check_system_map(tree)) == ["source-missing"]


# The repository's own map. Fails until the six system-map/ files are merged.


def test_repository_system_map_passes_every_rule():
    violations = check_system_map(ROOT)
    assert not violations, "\n".join(f"{violation.rule}: {violation.message}" for violation in violations)


def test_single_word_retired_synonym_is_not_reported_in_an_entry_that_does_not_cite_its_term(tmp_path):
    """'Lock' is retired for Deployment Backend only, so a Modal Sandbox CLI summary may use the word."""
    model = valid_model()
    find_entry(model, "modal-sandbox-cli")["summary"] = "Holds a Lock while it runs."
    assert check_system_map(build_tree(tmp_path, model)) == []


def test_multi_word_retired_synonym_is_reported_in_any_entry(tmp_path):
    """'Main Dashboard' is retired everywhere, so even a Modal Sandbox CLI summary may not use it."""
    model = valid_model()
    find_entry(model, "modal-sandbox-cli")["summary"] = "Lists the Main Dashboard pages."
    assert rules_of(check_system_map(build_tree(tmp_path, model))) == ["avoided-term"]


def test_glossary_term_names_are_removed_before_retired_words_are_matched(tmp_path):
    """'T3 Code Server' is a term; the word 'server' is retired only for Factory Backend, not inside the term name."""
    (tmp_path / "GLOSSARY.md").write_text(
        "**T3 Code Server**:\nA server that runs T3 Code.\n\n**Factory Backend**:\nThe API.\n_Avoid_: server\n"
    )
    scanned = Repository(tmp_path).without_terms("The T3 Code Server answers.")
    assert "server" not in scanned.casefold()


def test_next_js_dynamic_segment_is_an_exact_path_while_a_star_is_a_glob():
    """'[projectId]' is a literal Next.js folder name; a '*' in a code path is still a glob and is refused."""
    assert path_problem("resource-plane/apps/web/app/projects/[projectId]/page.tsx") is None
    assert path_problem("resource-plane/apps/web/app/projects/*/page.tsx")[0] == "path-glob"
