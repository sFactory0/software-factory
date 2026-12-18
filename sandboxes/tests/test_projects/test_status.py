"""`projects status`: one read-only report whose facts name their source or say unknown."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from sandbox.config_store import ConfigStoreError, StoredFile
from sandbox.projects._cli import create_parser
from sandbox.projects._cli import main as projects_main
from sandbox.projects._instructions import instruction_notice, read_instruction_status
from sandbox.projects._manifest import ProjectManifest, serialize_manifest
from sandbox.projects._status import (
    StatusSection,
    build_status,
    checkout_section,
    deployment_section,
    host_status,
    instruction_section,
    payload_section,
    recorded_section,
    remote_section,
    render_status,
    status_as_dict,
)


class Store:
    def __init__(self, manifest: ProjectManifest | None = None):
        self.manifest = manifest

    def read(self, repo: str):
        return (SimpleNamespace(content=b"manifest"), self.manifest) if self.manifest else (None, None)


def instruction(tmp_path: Path, body: dict | None = None):
    (tmp_path / "contract.json").write_text(json.dumps(body or {"contract": 1}))
    return instruction_section(read_instruction_status(tmp_path))


def test_compatible_instructions_are_usable_and_name_their_source(tmp_path):
    section = instruction(tmp_path, {"contract": 1, "refresh": "Relaunch."})
    assert section.state == "known"
    assert section.source == str(tmp_path / "contract.json")
    assert section.facts["usable"] is True


def test_an_incompatible_instruction_contract_blocks_and_prints_the_refresh_action(tmp_path):
    section = instruction(tmp_path, {"contract": 2, "refresh": "Use the current image."})
    assert section.state == "blocked"
    assert section.facts["usable"] is False
    assert "Use the current image." in "\n".join(section.lines)
    status = build_status("my-app", [section])
    assert "Use the current image." in status.next_action


def test_only_incompatible_or_unreadable_instructions_emit_a_command_warning(tmp_path):
    compatible = tmp_path / "compatible"
    compatible.mkdir()
    (compatible / "contract.json").write_text(json.dumps({"contract": 1}))
    incompatible = tmp_path / "incompatible"
    incompatible.mkdir()
    (incompatible / "contract.json").write_text(json.dumps({"contract": 5, "refresh": "Refresh it."}))

    assert instruction_notice(read_instruction_status(compatible)) is None
    warning = instruction_notice(read_instruction_status(incompatible))
    assert warning and "contract 5" in warning and "Refresh it." in warning


def test_a_bundle_without_a_contract_remains_usable_but_is_undeclared(tmp_path):
    section = instruction_section(read_instruction_status(tmp_path))
    assert section.state == "unknown"
    assert section.facts["usable"] is True
    assert "No instruction contract" in "\n".join(section.lines)


def test_recorded_features_and_unknown_sources_are_distinct():
    manifest = ProjectManifest(1, {"web": {"version": "1.3.0", "verified_commit": "a" * 40}})
    known = recorded_section(Store(manifest), "my-app")
    absent = recorded_section(Store(), "my-app")
    failing = recorded_section(SimpleNamespace(read=lambda repo: (_ for _ in ()).throw(OSError("offline"))), "my-app")

    assert known.state == "known" and "web 1.3.0" in known.lines[0]
    assert absent.state == "absent"
    assert failing.state == "unknown" and "OSError" in failing.error
    assert "a" * 12 in known.lines[0]


def test_remote_and_checkout_facts_are_separate_and_never_guess(tmp_path):
    remote = remote_section(None)
    checkout = checkout_section(tmp_path)
    assert remote.state == "unknown" and "GitHub access" in remote.error
    assert checkout.state == "unknown", "a non-git directory is not a readable checkout"


def test_payload_drift_points_to_sync_and_installed_drift_points_to_maintain():
    recorded = StatusSection("recorded", "Recorded features", "Project Store", "known", facts={"features": ["web"]})
    checkout = StatusSection("checkout", "Local checkout", "local checkout (git)", "known", facts={"path": "/app"})
    payload = StatusSection("payload", "Payload files", "installed packages", "known", facts={"differing": 2})
    installed = StatusSection("installed", "Installed packages", "node_modules", "known",
                              facts={"behind": ["web"]})
    remote = StatusSection("remote", "Default branch", "GitHub", "unknown", error="offline")
    deployment = StatusSection("deployment", "Deployed app", "Hosted App /api/health", "unknown", error="offline")

    dtype = build_status("my-app", [recorded, checkout, payload, installed, remote, deployment])
    assert dtype.next_action == "Restore the Factory-Owned files: `modal-sandbox projects sync my-app --dir /app`."

    no_payload = build_status("my-app", [recorded, checkout, installed, remote, deployment])
    assert "maintain-project" in no_payload.next_action and "web" in no_payload.next_action


def test_render_prints_each_source_and_the_next_action():
    status = build_status("my-app", [
        StatusSection("instructions", "Instructions", "/skills/contract.json", "known", ("contract 1",)),
        StatusSection("remote", "Default branch", "GitHub", "unknown", error="not configured"),
    ])
    text = render_status(status)
    assert "[GitHub]: unknown" in text
    assert "unknown: not configured" in text
    assert f"Next action: {status.next_action}" in text


def test_host_status_shows_only_host_visible_sections(tmp_path, monkeypatch):
    monkeypatch.setenv("FACTORY_SKILLS_DIR", str(tmp_path))
    (tmp_path / "contract.json").write_text(json.dumps({"contract": 1}))
    manifest = ProjectManifest(1, {"web": {"version": "1.3.0", "verified_commit": "a" * 40}})
    status = host_status(
        "my-app", Store(manifest), base_domain="apps.example.com",
        fetch=lambda url: {"status": "ok", "checks": {}},
    )
    keys = [section.key for section in status.sections]
    assert keys == ["instructions", "recorded", "remote", "deployment"]
    assert status.section("deployment").facts["url"] == "https://my-app.apps.example.com"


def test_deployment_health_reports_degraded_without_claiming_success():
    section = deployment_section(
        "my-app", ["database"], base_domain="apps.example.com",
        fetch=lambda url: {"status": "degraded", "checks": {"database": "unavailable"}},
    )
    assert section.state == "degraded"
    assert "database=unavailable" in "\n".join(section.lines)
    assert section.facts["passed"] is False


def test_status_parser_accepts_the_documented_options():
    args = create_parser().parse_args(["status", "my-app", "--dir", ".", "--json", "--offline", "--org", "org"])
    assert (args.repo, args.dir, args.json, args.offline, args.org) == ("my-app", ".", True, True, "org")


def test_status_without_a_repository_reports_instructions_only(capsys):
    assert projects_main(["status"]) == 0
    output = capsys.readouterr().out
    assert output.startswith("Factory Project status: (instructions only)")
    assert "Instructions [" in output
    assert "Pass a repository name" in output


def test_status_json_keeps_sources_states_and_next_action():
    status = build_status("my-app", [
        StatusSection("instructions", "Instructions", "/skills/contract.json", "known", ("contract 1",)),
    ])
    data = status_as_dict(status)
    assert data["repo"] == "my-app"
    assert data["sections"][0]["source"] == "/skills/contract.json"
    assert data["next_action"] == status.next_action


def test_a_missing_checkout_does_not_break_the_local_report(tmp_path):
    section = payload_section(None, None)
    assert section.state == "absent"
    status = build_status("my-app", [section, checkout_section(None)])
    assert status.next_action.startswith("Open the project in a workspace")


def test_status_command_reads_project_records_through_the_manifest_store(tmp_path, monkeypatch, capsys):
    content = serialize_manifest({"web": {"version": "1.3.0", "verified_commit": "a" * 40}})

    def read(path):
        return StoredFile(path, content, "sha") if path.endswith("features.yml") else None

    monkeypatch.setattr("sandbox.projects._status_cli.open_project_record_store", lambda: SimpleNamespace(read=read))
    monkeypatch.chdir(tmp_path)
    assert projects_main(["status", "my-app", "--offline", "--dir", "."]) == 0
    output = capsys.readouterr().out
    assert "Recorded features [Project Store]: known" in output
    assert "web 1.3.0 verified at " + "a" * 12 in output


def test_status_command_names_an_unavailable_project_store_without_crashing(tmp_path, monkeypatch, capsys):
    def unavailable():
        raise ConfigStoreError("the host is unreachable")

    monkeypatch.setattr("sandbox.projects._status_cli.open_project_record_store", unavailable)
    monkeypatch.chdir(tmp_path)
    assert projects_main(["status", "my-app", "--offline", "--dir", "."]) == 0
    output = capsys.readouterr().out
    assert "Project Store read failed (ConfigStoreError)" in output
    assert "Run the status command on the Factory Host or from a factory-repository Development Sandbox through the Factory Host" in output
