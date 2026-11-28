"""Real GitHub payload construction, template normalization, and primary-only AI."""

import base64
import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from sandbox.issues._github import GitHubFailure, IssueGitHub
from sandbox.scratchpad import FREE_SCRATCHPAD_MODELS, ScratchpadModelUnavailable, run_primary_scratchpad_json


def test_markdown_and_issue_form_templates_and_fallbacks():
    github = IssueGitHub("token")
    files = {
        "bug_report.md": "---\nname: Bug report\nlabels: bug\n---\n## Actual result\nDescribe the error.",
        "feature.yml": "name: Feature\ndescription: Request\nbody:\n  - type: textarea\n    attributes:\n      label: Proposed outcome\n      description: What do you need?\n  - type: dropdown\n    attributes:\n      label: Platform\n      options: [Web, Mobile]",
    }

    def request(_method, path, **_kwargs):
        if path.endswith("ISSUE_TEMPLATE"):
            return [{"name": name, "type": "file"} for name in files]
        return {"content": base64.b64encode(files[path.rsplit("/", 1)[1]].encode()).decode()}

    github.request = MagicMock(side_effect=request)
    templates = github.templates("owner/app")
    assert templates["bug"][1] == "## Actual result\nDescribe the error."
    assert "## Proposed outcome" in templates["feature"][1]
    assert "Available choices (do not assume an answer)" in templates["feature"][1]
    github.request.side_effect = GitHubFailure(404, "Missing")
    assert "Reproduction Steps" in github.templates("owner/app")["bug"][1]


def test_only_existing_approved_labels_and_actual_reviewed_payload(improved):
    github = IssueGitHub("token")
    github.request = MagicMock(return_value=[{"name": "bug"}, {"name": "ready-for-agent"}])
    assert github.labels("owner/app", "bug") == ["bug"]
    github.request.return_value = {"number": 9, "html_url": "https://github.com/owner/app/issues/9"}
    assert github.create(improved, ["bug"])["number"] == 9
    payload = github.request.call_args.kwargs["json"]
    assert payload["title"] == improved.title
    assert payload["body"].startswith(improved.body)
    assert "Unknown / not confirmed" in payload["body"]
    assert payload["labels"] == ["bug"]
    assert f"software-factory-issue-draft:{improved.id}" in payload["body"]


def test_reconcile_reads_paginated_bodies_without_search_index(improved):
    github = IssueGitHub("token")
    first = [{"number": n, "body": "unrelated"} for n in range(1, 101)]
    target = {"number": 102, "body": f"<!-- software-factory-issue-draft:{improved.id} -->",
              "html_url": "https://github.com/owner/app/issues/102"}
    github.request = MagicMock(side_effect=[first, [target]])
    assert github.reconcile(improved)["number"] == 102
    assert github.request.call_args.kwargs["params"]["page"] == 2
    github.request.side_effect = [[target, {**target, "number": 103}]]
    assert github.reconcile(improved) is None


def test_disabled_archived_or_renamed_repositories_are_rejected():
    github = IssueGitHub("token")
    for metadata in ({"full_name": "owner/app", "has_issues": False},
                     {"full_name": "owner/app", "has_issues": True, "archived": True},
                     {"full_name": "owner/renamed", "has_issues": True}):
        github.request = MagicMock(return_value=metadata)
        with pytest.raises(ValueError):
            github.validate("owner/app")


def test_primary_only_no_fallback_on_failure():
    with patch("sandbox.scratchpad._ai.resolve_opencode_binary", return_value="opencode"), \
         patch("sandbox.scratchpad._ai._run_opencode_response", side_effect=RuntimeError("unavailable")) as run:
        with pytest.raises(RuntimeError):
            run_primary_scratchpad_json("prompt")
        run.assert_called_once()
        assert run.call_args.args[1] == FREE_SCRATCHPAD_MODELS[0]
        assert run.call_args.kwargs["editor_only"] is True


def test_issue_ai_has_no_credentials_or_tool_access(monkeypatch):
    monkeypatch.setenv("GH_TOKEN", "private-github-token")
    monkeypatch.setenv("OPENCODE_API_KEY", "paid-key")
    payload = {"kind": "bug", "title": "Title", "body": "Body", "questions": []}
    output = json.dumps({"type": "text", "part": {"type": "text", "text": json.dumps(payload)}})
    with patch("sandbox.scratchpad._ai.resolve_opencode_binary", return_value="opencode"), \
         patch("sandbox.scratchpad._ai.subprocess.run", return_value=SimpleNamespace(returncode=0, stdout=output)) as run:
        response, model = run_primary_scratchpad_json("prompt")
        assert response == payload and model == FREE_SCRATCHPAD_MODELS[0]
        env = run.call_args.kwargs["env"]
        assert "GH_TOKEN" not in env and "OPENCODE_API_KEY" not in env
        assert json.loads(env["OPENCODE_CONFIG_CONTENT"])["permissions"] == [
            {"action": "*", "resource": "*", "effect": "deny"}]
        assert run.call_args.kwargs["cwd"] == env["HOME"]


def test_primary_quota_error_is_actionable_and_does_not_expose_cli_output():
    output = json.dumps({"type": "step_start"}) + "\n" + json.dumps({
        "type": "error", "error": {"message": "Free usage limit reached. Connect a provider or switch models."},
    })
    with patch("sandbox.scratchpad._ai.resolve_opencode_binary", return_value="opencode"), \
         patch("sandbox.scratchpad._ai.subprocess.run", return_value=SimpleNamespace(returncode=1, stdout=output, stderr="private diagnostic")) as run:
        with pytest.raises(ScratchpadModelUnavailable, match="free usage limit") as error:
            run_primary_scratchpad_json("prompt")
        assert "private diagnostic" not in str(error.value)
        assert "switch models" not in str(error.value)
        run.assert_called_once()
