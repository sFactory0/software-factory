"""`projects compare check` and `file`: the guard, the sha256 confirmation, the filing and its record. Fakes only."""

from __future__ import annotations

import re

import pytest
from compare_support import AUTH_ID, COMPARISON_PATH, REPO, WEB_ID, connected_store, make_report, proposal
from leak_support import LINE_40, EnvStore, FakeIssues, decrypt, sources
from projects_support import ROOT, tarball
from sandbox.projects._cli import create_parser
from sandbox.projects._compare_cli import run_compare
from sandbox.projects._comparison import ComparisonConflictError, ComparisonError, DecisionRefusedError, parse_report
from sandbox.projects._comparison_store import ComparisonStore
from sandbox.projects import _filing
from sandbox.projects._filing import FilingDeps, FilingError, build_deps, create_public_issue
from sandbox.projects._github import RemoteProjectRevision
from sandbox.projects._leak_secrets import SecretValues
from sandbox.projects._proposal_issue import HEADINGS, LABELS, FilingTargetError, compose_issue
from sandbox.projects._registry import load_registry, parse_registry

SECRET = "hunter2-longer-secret"
FACTORY = load_registry(ROOT / "app-template").distribution.repository


def credentials():
    return "example-org", "token-not-used"


def saved(report=None):
    memory, store = connected_store()
    store.save(REPO, parse_report(make_report() if report is None else report))
    memory.writes.clear()
    return memory, store


def run(argv, store, filing, *, environ=None, creds=credentials, registry=None):
    args = create_parser().parse_args(["compare", *argv])
    return run_compare(args, creds, store=store, registry=registry or load_registry(ROOT / "app-template"),
                       environ=environ or {}, filing=filing)


def deps(issues=None, **kwargs):
    return FilingDeps(sources(**kwargs), issues or FakeIssues())


def sha_of(out: str) -> str:
    return re.search(r"sha256: ([0-9a-f]{64})", out).group(1)


def test_check_passes_a_clean_proposal_and_prints_its_exact_text_and_sha(capsys):
    _, store = saved()
    issues = FakeIssues()
    assert run(["check", REPO, AUTH_ID], store, deps(issues)) == 0
    out = capsys.readouterr().out
    assert "passed the leak check" in out and f"would be filed on {FACTORY}" in out
    assert "Title: [ABSORB]: Revoke sessions on password change" in out and f"Proposal id: `{AUTH_ID}`" in out
    assert len(sha_of(out)) == 64 and issues.created == []


def test_the_issue_is_composed_from_the_stored_fields_in_a_fixed_template():
    _, store = saved()
    stored = store.read(REPO)[1].view().proposals[0]
    issue = compose_issue(stored, FACTORY)
    assert issue.title == "[ABSORB]: Revoke sessions on password change"
    assert issue.text.splitlines()[:3] == [f"Repository: {FACTORY}", "Labels: enhancement, absorption-proposal",
                                           f"Title: {issue.title}"]
    assert [m for m in re.findall(r"^## (.+)$", issue.body, re.M)] == list(HEADINGS)
    for text in (stored.evidence, stored.generality):
        assert text in issue.body
    assert issue.field_of(len(issue.lines)) == "template" and issue.field_of(999) == "text"


def test_the_public_issue_template_uses_the_same_headings_and_labels():
    template = (ROOT / ".github" / "ISSUE_TEMPLATE" / "absorption-proposal.md").read_text(encoding="utf-8")
    assert re.findall(r"^## (.+)$", template, re.M) == list(HEADINGS)
    labels = ", ".join(f'"{label}"' for label in LABELS)
    assert f"labels: [{labels}]" in template
    assert 'title: "[ABSORB]: "' in template and "No project name, no project code" in template


def test_check_refuses_a_leak_shows_no_text_and_files_nothing(capsys):
    _, store = saved(make_report(proposals=[proposal(evidence=f"Found in my-app: {SECRET}\n{LINE_40}")]))
    issues = FakeIssues()
    secrets = SecretValues(values={SECRET: "API_KEY in default.env"})
    assert run(["check", REPO, AUTH_ID], store, deps(issues, secrets=secrets)) == 1
    captured = capsys.readouterr()
    assert captured.out == "" and "REFUSED" in captured.err and "Nothing was filed" in captured.err
    for rule in ("project-name", "secret-value", "copied-line"):
        assert f"[{rule}]" in captured.err
    for forbidden in (SECRET, LINE_40, "my-app", "hunter2"):
        assert forbidden not in captured.out + captured.err
    assert issues.created == []


def test_check_runs_inside_a_sandbox_and_reports_the_vocabulary_warning(capsys):
    _, store = saved(make_report(proposals=[proposal(evidence="Rows in zorblax_entries need cleanup.")]))
    assert run(["check", REPO, AUTH_ID], store, deps(), environ={"SANDBOX_NAME": "box"}) == 0
    assert "warning [project-vocabulary]" in capsys.readouterr().out


def test_an_unknown_proposal_or_missing_comparison_is_refused():
    memory, store = connected_store()
    with pytest.raises(ComparisonError, match="No Comparison is saved"):
        run(["check", REPO, AUTH_ID], store, deps())
    _, store = saved()
    with pytest.raises(ComparisonError, match="not a proposal in the latest Comparison"):
        run(["check", REPO, "auth-nope"], store, deps())


def test_file_without_confirm_prints_the_text_and_hash_and_files_nothing(capsys):
    _, store = saved()
    issues = FakeIssues()
    assert run(["file", REPO, AUTH_ID], store, deps(issues)) == 0
    out = capsys.readouterr().out
    assert "Nothing was filed" in out and f"--confirm {sha_of(out)}" in out and issues.created == []


def test_file_with_the_matching_hash_files_one_new_issue_and_records_it(capsys):
    memory, store = saved()
    issues = FakeIssues()
    run(["file", REPO, AUTH_ID], store, deps(issues))
    digest = sha_of(capsys.readouterr().out)
    assert run(["file", REPO, AUTH_ID, "--confirm", digest.upper()], store, deps(issues)) == 0
    out = capsys.readouterr().out
    repository, title, body, labels = issues.created[0]
    assert len(issues.created) == 1 and repository == FACTORY and labels == LABELS
    assert title == "[ABSORB]: Revoke sessions on password change" and f"Proposal id: `{AUTH_ID}`" in body
    assert f"Filed https://github.com/{FACTORY}/issues/41" in out and "is filed as" in out
    _, stored = store.read(REPO)
    assert stored.decisions[AUTH_ID].status == "filed" and stored.decisions[AUTH_ID].issue_url.endswith("/issues/41")
    assert [p.status for p in stored.view().proposals] == ["filed", "draft"] and memory.writes == [COMPARISON_PATH]


def test_changing_one_character_changes_the_hash_and_the_old_hash_files_nothing(capsys):
    _, store = saved()
    issues = FakeIssues()
    run(["file", REPO, AUTH_ID], store, deps(issues))
    old = sha_of(capsys.readouterr().out)
    store.save(REPO, parse_report(make_report(proposals=[
        proposal(evidence="After a password change the old session still works; a test shows it!"), make_report()["proposals"][1]])))
    assert run(["file", REPO, AUTH_ID, "--confirm", old], store, deps(issues)) == 1
    captured = capsys.readouterr()
    assert "does not equal the sha256" in captured.err and issues.created == []
    assert sha_of(captured.out) != old
    for wrong in ("", "0" * 64, old[:-1], old + "0"):
        assert run(["file", REPO, AUTH_ID, "--confirm", wrong], store, deps(issues)) == 1
    assert issues.created == []


def test_a_failed_check_files_nothing_even_with_a_confirmation(capsys):
    _, store = saved(make_report(proposals=[proposal(evidence="Seen in my-app.")]))
    issues = FakeIssues()
    assert run(["file", REPO, AUTH_ID, "--confirm", "0" * 64], store, deps(issues)) == 1
    assert "[project-name]" in capsys.readouterr().err and issues.created == []
    assert store.read(REPO)[1].decisions == {}


def test_a_failed_file_run_prints_no_secret_and_no_matched_text(capsys):
    _, store = saved(make_report(proposals=[proposal(evidence=f"{SECRET} and {LINE_40} and my-app")]))
    secrets = SecretValues(values={SECRET: "API_KEY in default.env"})
    issues = FakeIssues()
    for extra in ([], ["--confirm", "0" * 64]):
        assert run(["file", REPO, AUTH_ID, *extra], store, deps(issues, secrets=secrets)) == 1
    captured = capsys.readouterr()
    assert captured.out == "" and issues.created == []
    for forbidden in (SECRET, "hunter2", LINE_40, "my-app"):
        assert forbidden not in captured.err


def test_a_changed_default_branch_is_checked_again_at_confirmation(capsys):
    _, store = saved()
    issues = FakeIssues()
    run(["file", REPO, AUTH_ID], store, deps(issues))
    digest = sha_of(capsys.readouterr().out)
    leaked = {"src/x.ts": "After a password change the old session still works; a test shows it.\n"}
    assert run(["file", REPO, AUTH_ID, "--confirm", digest], store, deps(issues, project=leaked)) == 1
    assert "[copied-line]" in capsys.readouterr().err and issues.created == []


def test_file_never_runs_inside_a_sandbox_and_reads_no_credentials():
    _, store = saved()
    issues = FakeIssues()

    def no_credentials():
        raise AssertionError("must refuse before reading credentials")

    with pytest.raises(ComparisonError, match="never runs inside a project's sandbox"):
        run(["file", REPO, AUTH_ID], store, deps(issues), environ={"SANDBOX_NAME": "box"}, creds=no_credentials)
    with pytest.raises(ComparisonError, match="never runs inside"):
        run(["file", REPO, AUTH_ID, "--record-filed", f"https://github.com/{FACTORY}/issues/9"], store, deps(issues),
            environ={"SANDBOX_NAME": "box"})
    assert issues.created == []


def test_a_filed_or_declined_proposal_is_not_filed(capsys):
    _, store = saved()
    store.record_decision(REPO, WEB_ID, "declined")
    issues = FakeIssues()
    with pytest.raises(DecisionRefusedError, match="declined by the operator"):
        run(["file", REPO, WEB_ID], store, deps(issues))
    run(["file", REPO, AUTH_ID], store, deps(issues))
    run(["file", REPO, AUTH_ID, "--confirm", sha_of(capsys.readouterr().out)], store, deps(issues))
    with pytest.raises(DecisionRefusedError, match="already filed as"):
        run(["file", REPO, AUTH_ID, "--confirm", "0" * 64], store, deps(issues))
    assert len(issues.created) == 1


def test_a_deferred_proposal_can_be_filed(capsys):
    _, store = saved()
    store.record_decision(REPO, AUTH_ID, "deferred")
    issues = FakeIssues()
    run(["file", REPO, AUTH_ID], store, deps(issues))
    assert run(["file", REPO, AUTH_ID, "--confirm", sha_of(capsys.readouterr().out)], store, deps(issues)) == 0


class FailingRecord(ComparisonStore):
    def record_decision(self, *args, **kwargs):
        raise ComparisonConflictError("The stored Comparison changed after it was read.")


def test_a_filing_that_cannot_be_recorded_says_so_and_how_to_finish(capsys):
    memory, store = saved()
    broken = FailingRecord(memory)
    issues = FakeIssues()
    run(["file", REPO, AUTH_ID], broken, deps(issues))
    digest = sha_of(capsys.readouterr().out)
    assert run(["file", REPO, AUTH_ID, "--confirm", digest], broken, deps(issues)) == 2
    err = capsys.readouterr().err
    url = f"https://github.com/{FACTORY}/issues/41"
    assert "The issue WAS created" in err and url in err and "Do not file it again" in err
    assert f"compare file {REPO} {AUTH_ID} --record-filed {url}" in err and len(issues.created) == 1
    assert store.read(REPO)[1].decisions == {}
    assert run(["file", REPO, AUTH_ID, "--record-filed", url], store, deps(issues)) == 0
    assert store.read(REPO)[1].decisions[AUTH_ID].issue_url == url and len(issues.created) == 1


@pytest.mark.parametrize("url", ["https://github.com/other/repo/issues/3", "https://example.com/x/issues/3",
                                 f"https://github.com/{FACTORY}/pull/3", f"https://github.com/{FACTORY}/issues/0"])
def test_record_filed_accepts_only_an_issue_of_the_filing_repository(url):
    _, store = saved()
    with pytest.raises(ComparisonError, match="URL of an issue on"):
        run(["file", REPO, AUTH_ID, "--record-filed", url], store, deps())


def test_record_filed_cannot_be_combined_with_confirm():
    _, store = saved()
    with pytest.raises(ComparisonError, match="do not combine"):
        run(["file", REPO, AUTH_ID, "--record-filed", f"https://github.com/{FACTORY}/issues/9", "--confirm", "0" * 64],
            store, deps())


def test_the_filing_target_is_the_distribution_repository_of_the_registry(capsys):
    _, store = saved()
    registry = parse_registry((ROOT / "app-template" / "features.json").read_text(encoding="utf-8").replace(
        FACTORY, "factory-org/the-factory"))
    issues = FakeIssues()
    run(["file", REPO, AUTH_ID], store, deps(issues), registry=registry)
    digest = sha_of(capsys.readouterr().out)
    run(["file", REPO, AUTH_ID, "--confirm", digest], store, deps(issues), registry=registry)
    assert issues.created[0][0] == "factory-org/the-factory"


def test_a_registry_without_a_distribution_repository_refuses():
    _, store = saved()
    registry = parse_registry('{"features": {"web": {"version": "1.0.0", "package": "@software-factory/web"}}}')
    with pytest.raises(FilingTargetError, match="distribution.repository"):
        run(["check", REPO, AUTH_ID], store, deps(), registry=registry)


def test_create_public_issue_posts_one_new_issue_and_nothing_else():
    calls = []

    def request(url, token, *, method, payload):
        calls.append((url, method, payload))
        return 201, {"html_url": f"https://github.com/{FACTORY}/issues/7"}

    assert create_public_issue(FACTORY, "t", "b", LABELS, "tok", request) == f"https://github.com/{FACTORY}/issues/7"
    assert calls == [(f"https://api.github.com/repos/{FACTORY}/issues", "POST",
                      {"title": "t", "body": "b", "labels": list(LABELS)})]


@pytest.mark.parametrize("response", [(403, {"message": "no"}), (200, {"html_url": f"https://github.com/{FACTORY}/issues/7"}),
                                      (201, {}), (201, {"html_url": "https://github.com/other/repo/issues/7"})])
def test_create_public_issue_refuses_anything_but_a_created_issue_in_the_target(response):
    with pytest.raises(FilingError, match="Nothing was filed"):
        create_public_issue(FACTORY, "t", "b", LABELS, "tok", lambda *a, **k: response)


def test_a_network_failure_while_creating_says_the_issue_may_exist():
    from sandbox.config_store import ConfigStoreError

    def request(*args, **kwargs):
        raise ConfigStoreError("Central Config Store request failed: TimeoutError")

    with pytest.raises(FilingError, match="may or may not have been created"):
        create_public_issue(FACTORY, "t", "b", LABELS, "tok", request)


def test_the_real_wiring_reads_the_project_the_factory_repository_and_the_env_files(monkeypatch, capsys):
    fetched = []

    def revision(owner, repo, token):
        return RemoteProjectRevision("main", ("a" if repo == "my-app" else "b") * 40)

    def download(owner, repo, commit, token):
        fetched.append((owner, repo, commit))
        return tarball({"README.md": "A small service.\n"}, top=f"{owner}-{repo}-1")

    monkeypatch.setattr(_filing, "get_default_branch_revision", revision)
    monkeypatch.setattr(_filing, "download_tarball", download)
    env = EnvStore({"default.env": "ENC:API_KEY=abcdef123456\n", "staging.env": "ENC:DB_PASS=stagingsecret1\n"})
    monkeypatch.setattr("sandbox.projects._leak_secrets.read_env_file_text",
                        lambda o, t, r, name, *, store, decrypt=None: _decrypted(store, name))
    _, store = saved(make_report(proposals=[proposal(evidence="Token tok-secret-token and abcdef123456 here.")]))
    built = build_deps("example-org", "my-app", "tok-secret-token", FACTORY, env, {})
    assert run(["check", REPO, AUTH_ID], store, built) == 1
    err = capsys.readouterr().err
    assert err.count("[secret-value]") == 2 and "the GitHub token" in err and "API_KEY in default.env" in err
    assert fetched == [("example-org", "my-app", "a" * 40), (*FACTORY.split("/"), "b" * 40)]
    for forbidden in ("tok-secret-token", "abcdef123456", "stagingsecret1"):
        assert forbidden not in err


def _decrypted(store, name):
    return decrypt(store.files[name]) if name in store.files else None


def test_the_real_wiring_inside_a_sandbox_never_decrypts_staging_env(monkeypatch, capsys):
    monkeypatch.setattr(_filing, "get_default_branch_revision", lambda o, r, t: RemoteProjectRevision("main", "a" * 40))
    monkeypatch.setattr(_filing, "download_tarball", lambda o, r, c, t: tarball({"README.md": "x\n"}))
    read = []
    monkeypatch.setattr("sandbox.projects._leak_secrets.read_env_file_text",
                        lambda o, t, r, name, *, store, decrypt=None: read.append(name) or "A=value-long-1\n")
    env = EnvStore({"default.env": "ENC:A=x\n", "staging.env": "ENC:B=y\n"})
    _, store = saved()
    built = build_deps("example-org", "my-app", "tok", FACTORY, env, {"SANDBOX_NAME": "box"})
    assert run(["check", REPO, AUTH_ID], store, built, environ={"SANDBOX_NAME": "box"}) == 1
    err = capsys.readouterr().err
    assert read == ["default.env"] and "[env-unreadable]" in err and "staging.env" in err


def test_the_command_line_refuses_file_in_a_sandbox_before_any_credential_or_network(monkeypatch, capsys):
    from sandbox.projects import _cli

    monkeypatch.setenv("SANDBOX_NAME", "box")
    monkeypatch.setattr(_cli, "_credentials", lambda *a: pytest.fail("credentials must not be read"))
    monkeypatch.setattr("sandbox.projects._compare_cli.open_project_record_store", lambda: object())
    assert _cli.main(["compare", "file", REPO, AUTH_ID, "--confirm", "0" * 64]) == 1
    assert "never runs inside a project's sandbox" in capsys.readouterr().err
