"""`modal-sandbox projects compare`: areas, save, show and decide, with fakes only."""

from __future__ import annotations

import json

import pytest
import yaml
from compare_support import (
    AUTH_ID,
    COMPARISON_PATH,
    MANIFEST_PATH,
    REPO,
    WEB_ID,
    connected_store,
    make_report,
    proposal,
)
from projects_support import ROOT
from sandbox.projects import _cli
from sandbox.projects._cli import create_parser, main
from sandbox.projects._compare_cli import run_compare
from sandbox.projects._comparison import ComparisonError, ComparisonInvalidError
from sandbox.projects._registry import load_registry


def credentials():
    return "example-org", "token-not-used"


def run(argv, store, tmp_path=None, *, environ=None, creds=credentials):
    args = create_parser().parse_args(["compare", *argv])
    return run_compare(args, creds, store=store, registry=load_registry(ROOT / "app-template"), environ=environ or {})


def write_report(tmp_path, data=None, name="report.yml"):
    path = tmp_path / name
    path.write_text(yaml.safe_dump(make_report() if data is None else data), encoding="utf-8")
    return str(path)


def test_areas_prints_the_checklist_with_registry_packages(capsys):
    assert run(["areas"], None) == 0
    out = capsys.readouterr().out
    for name in ("web", "db", "auth", "storage", "styling", "template", "payload", "skills", "docs", "tooling"):
        assert f"\n  {name} " in out
    assert "[@software-factory/db 1.1.0]" in out


def test_areas_json_needs_no_credentials_and_no_store(capsys):
    def no_credentials():
        raise AssertionError("areas must not need credentials")

    assert run(["areas", "--json"], None, creds=no_credentials) == 0
    rows = json.loads(capsys.readouterr().out)
    assert [row["area"] for row in rows][:5] == ["web", "db", "auth", "storage", "styling"]
    assert rows[1] == {"area": "db", "covers": rows[1]["covers"], "package": "@software-factory/db", "version": "1.1.0"}


def test_save_validates_stores_and_prints_the_proposal_ids(tmp_path, capsys):
    memory, store = connected_store()
    assert run(["save", REPO, write_report(tmp_path)], store) == 0
    out = capsys.readouterr().out
    assert "Saved the Comparison of example-org/my-app: 3 areas, 2 proposals." in out and AUTH_ID in out and WEB_ID in out
    assert memory.writes == [COMPARISON_PATH]


def test_save_reads_a_json_report_too(tmp_path, capsys):
    memory, store = connected_store()
    path = tmp_path / "report.json"
    path.write_text(json.dumps(make_report()), encoding="utf-8")
    assert run(["save", REPO, str(path)], store) == 0
    assert run(["save", REPO, str(path)], store) == 0
    assert "Already saved" in capsys.readouterr().out and memory.writes == [COMPARISON_PATH]


@pytest.mark.parametrize("data", [
    make_report(compared_commit="main"),
    make_report(proposals=[proposal(generality=None)]),
    make_report(proposals=[proposal(title=f"Practice {n}") for n in range(6)]),
])
def test_an_invalid_report_is_refused_and_nothing_is_written(tmp_path, data):
    memory, store = connected_store()
    with pytest.raises(ComparisonInvalidError):
        run(["save", REPO, write_report(tmp_path, data)], store)
    assert memory.writes == [] and COMPARISON_PATH not in memory.files


def test_a_report_file_that_is_not_yaml_or_json_is_refused(tmp_path):
    memory, store = connected_store()
    path = tmp_path / "broken.yml"
    path.write_text("areas: [unclosed", encoding="utf-8")
    with pytest.raises(ComparisonInvalidError, match="not valid YAML or JSON"):
        run(["save", REPO, str(path)], store)
    assert memory.writes == []


def test_show_prints_the_stored_comparison_with_each_proposals_status(tmp_path, capsys):
    _, store = connected_store()
    run(["save", REPO, write_report(tmp_path)], store)
    run(["decide", REPO, AUTH_ID, "deferred"], store)
    capsys.readouterr()
    assert run(["show", REPO], store) == 0
    out = capsys.readouterr().out
    assert "Comparison of example-org/my-app at commit " + "b" * 40 in out
    assert f"{AUTH_ID}  [deferred]  safer-default" in out and f"{WEB_ID}  [draft]  contracts" in out


def test_show_json_has_the_report_and_the_decisions(tmp_path, capsys):
    _, store = connected_store()
    run(["save", REPO, write_report(tmp_path)], store)
    run(["decide", REPO, AUTH_ID, "declined"], store)
    run(["save", REPO, write_report(tmp_path, make_report(proposals=[proposal(title="Other idea")]), "b.yml")], store)
    capsys.readouterr()
    assert run(["show", REPO, "--json"], store) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["repository"] == "example-org/my-app"
    assert [p["status"] for p in data["latest"]["proposals"]] == ["draft"]
    assert data["decisions"] == {AUTH_ID: {"status": "declined"}}


def test_show_text_lists_earlier_decisions_that_the_latest_comparison_left_out(tmp_path, capsys):
    _, store = connected_store()
    run(["save", REPO, write_report(tmp_path)], store)
    run(["decide", REPO, AUTH_ID, "declined"], store)
    run(["save", REPO, write_report(tmp_path, make_report(proposals=[]), "b.yml")], store)
    capsys.readouterr()
    run(["show", REPO], store)
    assert f"Earlier decisions:\n  {AUTH_ID}  [declined]" in capsys.readouterr().out


def test_show_without_a_comparison_exits_with_an_error(capsys):
    _, store = connected_store()
    assert run(["show", REPO], store) == 1
    assert "No Comparison is saved" in capsys.readouterr().err


def test_decide_records_the_decision_and_a_decision_survives_a_later_save(tmp_path, capsys):
    memory, store = connected_store()
    run(["save", REPO, write_report(tmp_path)], store)
    assert run(["decide", REPO, AUTH_ID, "declined"], store) == 0
    assert f"Recorded: {AUTH_ID} is declined for example-org/my-app." in capsys.readouterr().out
    with pytest.raises(ComparisonError, match="declined"):
        run(["save", REPO, write_report(tmp_path, name="again.yml")], store)
    assert yaml.safe_load(memory.files[COMPARISON_PATH].content)["decisions"] == {AUTH_ID: {"status": "declined"}}


def test_decide_accepts_only_declined_or_deferred():
    with pytest.raises(SystemExit):
        create_parser().parse_args(["compare", "decide", REPO, AUTH_ID, "filed"])


def test_decide_refuses_inside_a_sandbox_before_credentials_or_writes(tmp_path):
    memory, store = connected_store()
    run(["save", REPO, write_report(tmp_path)], store)
    before = memory.files[COMPARISON_PATH]

    def no_credentials():
        raise AssertionError("decide must refuse before it reads credentials")

    with pytest.raises(ComparisonError, match="never runs inside a project's sandbox"):
        run(["decide", REPO, AUTH_ID, "declined"], store, environ={"SANDBOX_NAME": "my-app-sandbox"}, creds=no_credentials)
    assert memory.files[COMPARISON_PATH] == before


def test_main_reports_the_sandbox_refusal_as_an_error_with_exit_code_1(monkeypatch, capsys):
    monkeypatch.setenv("SANDBOX_NAME", "my-app-sandbox")
    monkeypatch.setattr(_cli, "_credentials", lambda *a, **k: pytest.fail("decide must refuse before credentials"))
    assert main(["compare", "decide", REPO, AUTH_ID, "declined"]) == 1
    assert "never runs inside a project's sandbox" in capsys.readouterr().err


def test_save_and_show_still_run_inside_a_sandbox(tmp_path):
    _, store = connected_store()
    sandbox = {"SANDBOX_NAME": "my-app-sandbox"}
    assert run(["save", REPO, write_report(tmp_path)], store, environ=sandbox) == 0
    assert run(["show", REPO], store, environ=sandbox) == 0


def test_nothing_is_written_to_the_project_only_the_comparison_file(tmp_path):
    memory, store = connected_store()
    manifest = memory.files[MANIFEST_PATH]
    run(["save", REPO, write_report(tmp_path)], store)
    run(["decide", REPO, WEB_ID, "deferred"], store)
    assert set(memory.writes) == {COMPARISON_PATH} and memory.files[MANIFEST_PATH] == manifest
    assert set(memory.files) == {MANIFEST_PATH, COMPARISON_PATH}


def test_a_repository_name_with_a_path_is_refused(tmp_path):
    memory, store = connected_store()
    with pytest.raises(ValueError, match="bare GitHub repository name"):
        run(["save", "../other", write_report(tmp_path)], store)
    assert memory.writes == []


def test_compare_without_a_command_prints_help_and_exits_2(capsys):
    assert main(["compare"]) == 2
    assert "areas" in capsys.readouterr().err
