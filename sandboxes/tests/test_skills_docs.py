"""Documentation and System Map contracts for Shared Agent Skills in the config repository."""

from __future__ import annotations

import json
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


def test_adr_0253_is_recorded_and_amends_the_image_and_config_store_records():
    adr = ROOT / "docs/adr/0253-shared-agent-skills-live-in-the-config-repository.md"
    assert adr.is_file()
    text = adr.read_text(encoding="utf-8")
    for phrase in (
        "runtime home is `skills/` in the GitHub `config` repository",
        "fresh launches read `config/skills/` host-side",
        "fail-closed",
        "Filesystem Snapshots keep their captured skills",
        "atomic",
        "Amends [ADR 0201]",
        "and [ADR 0211]",
    ):
        assert phrase.lower() in text.lower(), phrase
    index = (ROOT / "docs/adr/index.md").read_text(encoding="utf-8")
    assert "0253-shared-agent-skills-live-in-the-config-repository.md" in index
    assert "0253-shared-agent-skills-live-in-the-config-repository.md" in (ROOT / "mkdocs.yml").read_text()
    for number in ("0201", "0211"):
        amended = next((ROOT / "docs/adr").glob(f"{number}-*.md")).read_text(encoding="utf-8")
        assert "0253-shared-agent-skills-live-in-the-config-repository.md" in amended
        row = next(line for line in index.splitlines() if line.startswith(f"| **{number}** |"))
        assert "0253-shared-agent-skills-live-in-the-config-repository.md" in row
    adr_0201 = next((ROOT / "docs/adr").glob("0201-*.md")).read_text(encoding="utf-8")
    assert "sandboxes/tests/test_skills_launch_injection.py" in adr_0201
    for number in ("0216", "0222"):
        feedback_adr = next((ROOT / "docs/adr").glob(f"{number}-*.md")).read_text(encoding="utf-8")
        assert "no longer changes the Development Sandbox environment fingerprint" in feedback_adr


def test_glossary_and_guides_describe_the_runtime_home_dashboard_and_launch_behavior():
    glossary = (ROOT / "GLOSSARY.md").read_text(encoding="utf-8")
    entry = glossary.split("**Shared Agent Skills**:", 1)[1].split("\n\n", 1)[0]
    for phrase in ("config", "skills/", "Skills", "sandboxes/shared/skills/", "snapshot"):
        assert phrase.lower() in entry.lower(), phrase
    for relative in (
        "docs/guides/control-plane.md",
        "docs/guides/ai-tooling.md",
        "docs/guides/project-workflows.md",
        "dashboard/README.md",
        "docs/architecture/runtimes.md",
        "docs/index.md",
        "readme.md",
    ):
        text = (ROOT / relative).read_text(encoding="utf-8")
        assert "skills" in text.lower(), relative
        assert "config" in text.lower(), relative
    control_plane = (ROOT / "docs/guides/control-plane.md").read_text(encoding="utf-8")
    for phrase in ("**Skills (`/skills`)**", "`GET` | `/api/skills`", "`POST` | `/api/skills/commit`", "GitHub connection check"):
        assert phrase in control_plane, phrase
    tooling = (ROOT / "docs/guides/ai-tooling.md").read_text(encoding="utf-8")
    for phrase in ("Shared Agent Skills", "`.agents/skills/`", "`/skills`", "fail", "snapshot"):
        assert phrase.lower() in tooling.lower(), phrase
    dashboard = (ROOT / "dashboard/README.md").read_text(encoding="utf-8")
    for phrase in ("`/skills` (Skills)", "react-markdown", "line diff", "stale repository head"):
        assert phrase in dashboard, phrase


def test_public_skill_seed_files_point_runtime_edits_at_config_skills_and_the_dashboard():
    skill = (ROOT / "sandboxes/shared/skills/run-project/SKILL.md").read_text(encoding="utf-8")
    assert "config/skills/run-project/" in skill
    assert "`/skills`" in skill
    assert "Central Config Store" not in skill
    contract = json.loads((ROOT / "sandboxes/shared/skills/contract.json").read_text(encoding="utf-8"))
    assert "config/skills" in contract["refresh"]
    assert "/skills" in contract["refresh"]
    assert "fresh" in contract["refresh"].lower()


def test_system_map_entries_name_the_skills_store_api_and_page():
    entries = {}
    for name in ("entry-points", "ui", "storage", "runtimes", "registries"):
        document = yaml.safe_load((ROOT / f"system-map/{name}.yaml").read_text(encoding="utf-8"))
        entries.update({entry["id"]: entry for entry in document["entries"]})
    assert "0253" in entries["shared-agent-skills-api"]["adrs"]
    assert "0253" in entries["ui-factory-skills-page"]["adrs"]
    assert "0253" in entries["store-central-config"]["adrs"]
    assert "sandboxes/sandbox/skills/" in entries["shared-agent-skills-api"]["code"]
    assert "dashboard/apps/web/app/skills/page.tsx" in entries["ui-factory-skills-page"]["code"]
    assert "skills/" in entries["store-central-config"]["summary"]
    assert "skills" not in (ROOT / "sandboxes/shared/image/manifest.yaml").read_text(encoding="utf-8").split("layers:", 1)[0]
