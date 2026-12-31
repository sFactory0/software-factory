"""Keep current user documentation aligned with executable public interfaces."""

from pathlib import Path
import json
import os
import re
import shlex
import tomllib
from urllib.parse import unquote, urlsplit

import pytest
import yaml

from sandbox.app_deploy._cli import build_deploy_app_parser
from sandbox.caddy_deploy import build_caddy_parser
from sandbox.dashboard_deploy import build_dashboard_deploy_parser
from sandbox.web import app as web_app
from sandbox.infra_deploy import create_parser as infra_parser
from scripts.create_app import create_parser as scaffold_parser


ROOT = Path(__file__).resolve().parents[2]
CLI_REFERENCE = ROOT / "docs/guides/cli.md"
CONTROL_PLANE_GUIDE = ROOT / "docs/guides/control-plane.md"
RUN_PROJECT_SKILL = ROOT / "sandboxes/shared/skills/run-project/SKILL.md"
REPORT_BUG_SKILL = ROOT / "sandboxes/shared/skills/report-bug/SKILL.md"
# Ignored output that a build, an interpreter or a test run leaves behind. It is never source, so a retired path that holds only it
# has no surviving module or route (ADR 0187 amendment 2026-12-28).
GENERATED_DIRECTORIES = frozenset({".cache", ".next", ".pytest_cache", "__pycache__", "build", "dist", "node_modules"})


def surviving_sources(retired: Path) -> list[str]:
    """The files still under a retired path, leaving out ignored generated output. `Path.exists()` alone would count a stale
    cache that outlived its source as a surviving module or route."""
    if retired.is_file():
        return [retired.name]
    survivors = []
    for directory, subdirectories, files in os.walk(retired):
        subdirectories[:] = [name for name in subdirectories if name not in GENERATED_DIRECTORIES and not name.endswith(".egg-info")]
        survivors.extend(str((Path(directory) / name).relative_to(retired)) for name in files if not name.endswith(".pyc"))
    return sorted(survivors)


def assert_retired(retired: Path) -> None:
    """The retired path is gone: no source file, module or route remains under it."""
    survivors = surviving_sources(retired)
    assert not survivors, f"{retired} still holds source: {survivors}"


@pytest.mark.parametrize(
    ("parser_factory", "start", "end"),
    [
        (infra_parser, "## Resource Plane & VPS", "## Database & Storage"),
        (build_dashboard_deploy_parser, "### `modal-sandbox infra dashboard`", "### `modal-sandbox infra dashboards`"),
        (scaffold_parser, "## Application Scaffolding", "## Deploying Hosted Apps"),
        (build_deploy_app_parser, "## Deploying Hosted Apps", "## Host Ingress"),
        (build_caddy_parser, "## Host Ingress", None),
    ],
)
def test_cli_options_have_reference_entries(parser_factory, start, end):
    reference = CLI_REFERENCE.read_text().split(start, 1)[1]
    if end:
        reference = reference.split(end, 1)[0]
    documented = set(re.findall(r"--[a-z][a-z0-9-]*", reference))
    missing = []
    for action in parser_factory()._actions:
        options = [s for s in action.option_strings if s.startswith("--") and s != "--help"]
        if options and not documented.intersection(options):
            missing.append(options[0])
    assert not missing, f"Missing options in {start}: {missing}"


def test_installed_commands_are_documented():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())
    reference = CLI_REFERENCE.read_text()
    readme_text = (ROOT / "readme.md").read_text()
    missing_cli = [name for name in project["project"]["scripts"] if name not in reference]
    missing_readme = [name for name in project["project"]["scripts"] if name not in readme_text]
    assert not missing_cli, f"Installed commands missing from CLI reference: {missing_cli}"
    assert not missing_readme, f"Installed commands missing from readme.md: {missing_readme}"


def test_run_project_skill_has_the_sandbox_gates_and_local_environment_rules():
    skill = RUN_PROJECT_SKILL.read_text()
    for phrase in (
        "never launches a sandbox",
        "SANDBOX_NAME",
        "ADMIN_SANDBOX=1",
        "FACTORY_API_TOKEN",
        "GET /api/factory-test-user",
        "local-dev-login --prepare-env",
        "pull-repo-env",
        "report-bug",
    ):
        assert phrase in skill, f"run-project skill lost the rule: {phrase}"
    assert "Central Config Store" not in skill
    assert "RUN_ORG_APP_LOGIN_" not in skill, "run-project still names the retired login variables (ADR 0234)"
    for removed in ("projects status", "projects detect", "Project Store", "adopt-project", "maintain-project", "current-state"):
        assert removed not in skill


def test_admin_sandbox_skill_and_doc_contracts():
    checks = {
        "sandboxes/shared/skills/deploy-project/SKILL.md": ("ADMIN_SANDBOX", "Admin Sandbox", "Is this admin sandbox?", "non-admin project sandbox"),
        "sandboxes/shared/skills/create-project/SKILL.md": ("A non-admin project sandbox never holds",),
        "sandboxes/shared/skills/modify-project/SKILL.md": ("Admin Sandbox", "non-admin sandbox"),
        "sandboxes/shared/skills/report-bug/SKILL.md": ("Non-admin sandboxes are refused",),
        "sandboxes/shared/skills/run-project/SKILL.md": ("ADMIN_SANDBOX=1", "Admin Sandbox"),
        "sandboxes/shared/skills/run-project/signal-ownership.md": ("Admin Sandbox", "factory-test-user"),
        "docs/architecture/secrets.md": ("Admin Sandbox", "non-admin sandboxes", "Fresh dashboard Admin Sandbox launches", "Non-admin sandboxes receive no age private key; they receive only `AGE_RECIPIENT`, the public half."),
        "docs/architecture/runtimes.md": ("Admin Sandbox", "non-admin launch gets neither default", "Fresh Dashboard/API Admin Sandbox launches", "A Modal launch targeting the Software Factory repository with Modal tooling enabled"),
        "docs/architecture/snapshots.md": ("`admin`", "restores non-admin rather than becoming frozen"),
        "docs/guides/deploying-documentation.md": ("Fresh Modal launches targeting the Software Factory repository with Modal tooling enabled (the fresh Admin Sandbox default) install these requirements automatically.",),
        "docs/guides/resource-plane-deployment.md": ("non-admin project sandboxes never receive",),
        "docs/reference/credentials.md": ("Admin Sandbox", "Never an Admin Sandbox", "non-admin sandboxes remain refused"),
        "docs/reference/environment.md": ("Admin Sandboxes", "factory-test-user"),
        "system-map/auth.yaml": ("Admin Sandboxes", "never delivered to a non-admin sandbox"),
    }
    for relative, phrases in checks.items():
        text = (ROOT / relative).read_text()
        for phrase in phrases:
            assert phrase in text, f"{relative} lost Admin Sandbox wording: {phrase}"
        assert "FACTORY_REPOSITORY_SANDBOX" not in text, f"{relative} still names retired marker"


def test_three_workflow_skills_end_with_the_report_bug_pointer():
    for path in (
        ROOT / "sandboxes/shared/skills/create-project/SKILL.md",
        RUN_PROJECT_SKILL,
        ROOT / "sandboxes/shared/skills/deploy-project/SKILL.md",
    ):
        tail = "\n".join(path.read_text().strip().splitlines()[-6:])
        assert "report-bug" in tail, (
            f"{path.parent.name} does not end with the report-bug pointer"
        )


def test_report_bug_skill_states_the_safety_rules():
    skill = REPORT_BUG_SKILL.read_text()
    for phrase in (
        "failing step",
        "Owner:",
        "Never paste",
        "Should we modify the codebase?",
        "It never files an issue on its own",
        "Non-admin sandboxes are refused",
    ):
        assert phrase in skill, f"report-bug skill lost the rule: {phrase}"


def test_public_docs_do_not_reference_private_org_repo():
    public_files = [
        ROOT / name
        for name in (
            "readme.md",
            "CONTRIBUTING.md",
            "SECURITY.md",
            "CODE_OF_CONDUCT.md",
            "GLOSSARY.md",
            "mkdocs.yml",
            "app-template/README.md",
            "dashboard/README.md",
            "resource-plane/README.md",
            "resource-plane/GLOSSARY.md",
        )
    ]
    public_files.extend(
        path
        for path in (ROOT / "docs").rglob("*.md")
        if not path.is_symlink()
        and path.relative_to(ROOT / "docs").parts[0] not in ("adr", "research")
    )
    public_files.extend(sorted(path for path in (ROOT / "system-map").glob("*") if path.is_file()))
    stale = [
        str(path.relative_to(ROOT))
        for path in public_files
        if "sFactory0/software-factory" in path.read_text()
    ]
    assert not stale, f"Public docs still reference private sFactory0/software-factory: {stale}"


def test_mcp_reference_uses_registered_tool_names():
    source = (ROOT / "resource-plane/apps/web/mcp/server.ts").read_text()
    tools = set(re.findall(r'server\.registerTool\(\s*"([^"]+)"', source))
    assert tools, "No MCP tool registrations found"
    for relative in ("docs/architecture/resource-plane.md", "resource-plane/README.md"):
        reference = (ROOT / relative).read_text()
        documented = set(re.findall(r"\| `([a-z_]+)` \|", reference))
        assert documented == tools, f"MCP reference differs from registered tools: {relative}"


def test_current_documentation_local_links_resolve():
    # Historical ADRs retain their original context and paths. Symlinked site
    # pages are checked through their canonical root documents instead.
    sources = [
        ROOT / name
        for name in (
            "AGENTS.md", "readme.md", "CONTRIBUTING.md", "SECURITY.md", "GLOSSARY.md",
            "app-template/README.md", "dashboard/README.md", "resource-plane/README.md", "resource-plane/GLOSSARY.md",
        )
    ]
    sources.extend(
        path for path in (ROOT / "docs").rglob("*.md")
        if "adr" not in path.relative_to(ROOT / "docs").parts and not path.is_symlink()
    )
    broken = []
    for source in sources:
        for target in re.findall(r"\]\(([^\s)]+)", source.read_text()):
            parsed = urlsplit(target)
            if parsed.scheme == "file":
                broken.append(f"{source.relative_to(ROOT)}: machine-local URL {target}")
            elif not parsed.scheme and parsed.path:
                destination = source.parent / unquote(parsed.path)
                if not destination.exists():
                    broken.append(f"{source.relative_to(ROOT)}: {target}")
    assert not broken, "Unresolved documentation links:\n" + "\n".join(broken)


def test_all_adrs_are_indexed_and_in_nav():
    adrs = sorted(
        path.name
        for path in (ROOT / "docs/adr").glob("*.md")
        if path.name != "index.md"
    )
    adr_index = (ROOT / "docs/adr/index.md").read_text()
    mkdocs_nav = (ROOT / "mkdocs.yml").read_text()
    missing_from_index = [name for name in adrs if name not in adr_index]
    missing_from_nav = [name for name in adrs if name not in mkdocs_nav]
    assert not missing_from_index, f"ADRs missing from docs/adr/index.md: {missing_from_index}"
    assert not missing_from_nav, f"ADRs missing from mkdocs.yml nav: {missing_from_nav}"


def test_resource_plane_agent_docs_match_root_shared_templates():
    root_agents = ROOT / "docs/agents"
    local_agents = ROOT / "resource-plane/docs/agents"
    for name in ("domain.md", "issue-tracker.md", "triage-labels.md"):
        assert (local_agents / name).read_text() == (root_agents / name).read_text(), (
            f"resource-plane/docs/agents/{name} drifted from docs/agents/{name}"
        )
    for name in ("downloads.md", "pending-work.md"):
        assert not surviving_sources(local_agents / name), (
            f"resource-plane/docs/agents/{name} duplicates a root-only agent template"
        )


def test_triage_labels_use_the_canonical_gate_vocabulary():
    triage = (ROOT / "docs/agents/triage-labels.md").read_text()
    for label in (
        "blocked",
        "ready-for-agent",
        "needs-operator-decision",
        "needs-operator-action",
        "approved-action-pending",
        "waiting-on-issue",
        "waiting-for-deployment",
    ):
        assert f"`{label}`" in triage, f"triage-labels.md does not name `{label}`"
    assert "`only-live-verification`" not in triage, "triage-labels.md kept the retired legacy label"
    for phrase in (
        "may sit beside either state label",
        "open native blocker",
        "remaining scope routed to an open origin issue",
        "body names the blocking issue(s)",
        "clears when no dependency or routed-scope gate remains",
    ):
        assert phrase in triage, f"triage-labels.md lost the cause-label rule: {phrase}"
    for relative in (
        "docs/agents/pending-work.md",
        ".agents/skills/complete-pending-work/SKILL.md",
    ):
        text = (ROOT / relative).read_text()
        for label in ("blocked", "needs-operator-decision", "needs-operator-action", "waiting-on-issue"):
            assert f"`{label}`" in text, f"{relative} does not name `{label}`"
        assert "no dependency or routed-scope gate remains" in text, f"{relative} does not clear waiting-on-issue"
    listed = (ROOT / ".agents/skills/list-operator-decisions/SKILL.md").read_text()
    assert "changes no labels" in listed
    for relative in (
        ".agents/skills/create-issue/SKILL.md",
    ):
        text = (ROOT / relative).read_text()
        for label in ("blocked", "needs-operator-action", "approved-action-pending", "waiting-on-issue", "waiting-for-deployment"):
            assert f"`{label}`" in text, f"{relative} does not name `{label}`"
    assert_retired(ROOT / ".agents/skills/next-issue")
    assert_retired(ROOT / ".agents/skills/complete-live-verification")
    assert not (ROOT / ".agents/skills/create-pending-work").exists()
    active_docs = [
        *(ROOT / ".agents/skills").rglob("*.md"),
        *(ROOT / "docs/agents").glob("*.md"),
        ROOT / "readme.md",
        ROOT / "resource-plane/AGENTS.md",
        ROOT / "app-template/skills-starter/AGENTS.md",
    ]
    retired = re.compile(
        r"(?<![\w-])(?:needs-info|next-issue|needs-live-verification|needs-decision|needs-operator|"
        r"complete-live-verification|only-live-verification|create-pending-work)(?![\w-])"
    )
    stale = [
        str(path.relative_to(ROOT))
        for path in active_docs
        if retired.search(path.read_text())
    ]
    assert not stale, f"stale label or retired skill names: {stale}"


def test_complete_pending_work_uses_optional_count_and_bounded_claim_rounds():
    contract = (ROOT / "docs/agents/pending-work.md").read_text()
    for phrase in (
        "The selection is fixed per claim round",
        "`remaining` is `count` minus the selected work items already claimed in earlier rounds",
        "no other item replaces it",
        "A later round claims only remaining capacity; it never replaces an item selected in an earlier round",
        "It never waits, sleeps or polls for future items",
        "walk --select open --count <remaining> --order oldest",
        "releases a claim made only to relabel the item after relabeling and before the next walk",
        "clears `waiting-on-issue` when no dependency or routed-scope gate remains",
        "applies `ready-for-agent` only when nothing else gates the item",
        "Run-level outcomes stay singular across all rounds",
    ):
        assert phrase in contract, f"pending-work.md lost bounded claim-round rule: {phrase}"
    for relative, phrases in {
        ".agents/skills/complete-pending-work/SKILL.md": (
            "bounded claim rounds",
            "Run-level outcomes remain singular across all claim rounds",
            "for this round: the round's newly claimed items",
            "Release each claim made only to relabel the item after relabeling and before the next walk",
            "remaining = count - total claimed",
            "Record run outcomes, report and release (once after the final pass)",
            "one final claim release",
            "never wait, sleep or poll for future work",
        ),
        ".agents/skills/implement-work/SKILL.md": (
            "each claim round's fixed selection",
            "run-wide `count`, per-round selection",
            "another claim round may fill only unclaimed capacity",
        ),
        "readme.md": (
            "run-wide hard cap",
            "bounded claim rounds",
            "relabels the open items its rounds' merges or closures unblock",
            "releasing relabel-only claims before refilling remaining count capacity",
        ),
    }.items():
        text = (ROOT / relative).read_text()
        for phrase in phrases:
            assert phrase in text, f"{relative} lost bounded claim-round rule: {phrase}"
    adr = (
        ROOT / "docs/adr/0237-pending-work-counts-bound-the-queue-and-labels-are-the-handoff.md"
    ).read_text()
    for phrase in (
        "## Amendment: bounded claim rounds (2026-12-27)",
        "run-wide hard cap on total selected work items",
        "still consume their count slots and are never replaced",
        "Conflict checks run per round",
        "Run-level outcomes stay singular across all rounds",
        "relabel-only claims released before refill",
    ):
        assert phrase in adr, f"ADR 0237 lost bounded claim-round amendment: {phrase}"
    for relative, phrases in {
        "docs/agents/pending-work.md": (
            "When `count` is omitted, every currently free eligible work item is selected.",
            "when `count` is omitted, each round takes every currently free item",
            "When `count` is omitted, each round selects every currently free eligible item instead.",
            "claim every free match when `--count` is omitted",
            "claiming every currently free open item each round and starting another round in the same invocation only when the pass made durable progress (updates, labels, closures or recorded requests created or freed new ready work, or a walk claimed at least one item) and free open work exists",
        ),
        ".agents/skills/list-operator-decisions/SKILL.md": (
            "$list-operator-decisions [count | #<id> ...]",
            "Usage: list-operator-decisions [count | #<id> ...]",
            "one bounded pass",
            "changes no labels",
        ),
        ".agents/skills/complete-pending-work/SKILL.md": (
            "`count` is an optional single shared run-wide hard cap on total claimed work items across both phases",
            "With `count` omitted and no `#<id>` given, each round claims every currently free open item and the run repeats only on durable progress; a full pass that makes no durable progress stops even if a failed walk left a free open item, reporting failed and held items.",
            "When `count` is omitted and a free open item exists, start another claim round in step 1 with no `--count`",
            "Usage: complete-pending-work [count | #<id> ...] [deploy]",
        ),
        "readme.md": (
            "an optional positive count as a run-wide hard cap",
            "When count is omitted, each bounded claim round claims every currently free open PR and issue and repeats in the same run only when the pass made durable progress (updates, labels, closures or recorded requests created or freed new ready work, or a walk claimed at least one item) and free open work exists",
            "each bounded claim round claims every currently free open PR and issue",
            "before refilling remaining count capacity when a count was given or before the next omitted-count round",
        ),
        "docs/adr/0237-pending-work-counts-bound-the-queue-and-labels-are-the-handoff.md": (
            "## Amendment: omitted count selects every free item (2026-12-29)",
            "`count` is an optional run-wide hard cap; omitting it selects every currently free eligible work item.",
            "One newest-first walk claims every free open work item, including `blocked`, unlabeled and `ready-for-agent` items.",
            "each round claims every currently free `ready-for-agent` item",
            "starts another round when a walk claims at least one item, and stops when a walk claims nothing",
            "The walk JSON `count` is `null` when omitted.",
            "Acceptance example: with four free `ready-for-agent` items, `complete-pending-work` with no count claims all four in round 1; if its merges unblock one more, round 2 claims it; round 3 claims nothing and stops. With explicit count `2`, the run claims at most two.",
        ),
    }.items():
        text = (ROOT / relative).read_text()
        for phrase in phrases:
            assert phrase in text, f"{relative} lost omitted-count rule: {phrase}"


def test_question_tool_is_named_only_in_the_allowlisted_contracts():
    """Restated channel rules drift from their owner, so only the owner, its sandbox copy and the never-ask caller
    may name the tool."""
    owner = ".agents/skills/detailed-questions/SKILL.md"
    mirror = "sandboxes/shared/skills/detailed-questions/SKILL.md"
    allowlist = {owner, mirror, ".agents/skills/complete-pending-work/SKILL.md"}
    scanned = [
        *(ROOT / ".agents/skills").rglob("*.md"),
        *(ROOT / "sandboxes/shared/skills").rglob("*.md"),
        *(ROOT / "docs/agents").glob("*.md"),
    ]
    naming_the_tool = {
        path.relative_to(ROOT).as_posix() for path in scanned if "AskUserQuestion" in path.read_text()
    }
    stray = sorted(naming_the_tool - allowlist)
    assert not stray, f"AskUserQuestion restated outside the allowlist; reference detailed-questions instead: {stray}"
    assert owner in naming_the_tool, "detailed-questions no longer states the plain-chat channel rule"
    missing = sorted(path for path in allowlist if not (ROOT / path).is_file())
    assert not missing, f"allowlisted files are missing: {missing}"


def test_sandbox_detailed_questions_matches_the_owner_skill():
    """Sandboxes install only sandboxes/shared/skills, so the owner is mirrored there (ADR 0243)."""
    owner = (ROOT / ".agents/skills/detailed-questions/SKILL.md").read_bytes()
    mirror = (ROOT / "sandboxes/shared/skills/detailed-questions/SKILL.md").read_bytes()
    assert mirror == owner, "sandboxes/shared/skills/detailed-questions drifted from the owner"
    assert b"Instruction contract" not in mirror
    assert b"up to 5 questions" in owner and b"no upper cap on chat rounds" in owner and b"unique across rounds" in owner


def test_removed_shared_skills_and_routes_are_absent():
    removed = {"adopt-project", "maintain-project", "current-state"}
    skill_dirs = {path.parent.name for path in (ROOT / "sandboxes/shared/skills").glob("*/SKILL.md")}
    assert not (removed & skill_dirs), sorted(removed & skill_dirs)
    contract = json.loads((ROOT / "sandboxes/shared/skills/contract.json").read_text())
    assert set(contract["skills"]) == skill_dirs, "contract.json and the skill folders disagree"
    assert not (removed & set(contract["skills"]))
    for retired in (
        "docs/guides/connecting-projects.md",
        ".github/ISSUE_TEMPLATE/absorption-proposal.md",
        "sandboxes/sandbox/projects",
        "dashboard/apps/web/app/projects",
        "dashboard/apps/web/lib/projects.ts",
        "app-template/features.json",
        "app-template/VERSION",
    ):
        assert_retired(ROOT / retired)
    current_skills = [*(ROOT / "sandboxes/shared/skills").rglob("*.md")]
    for path in current_skills:
        text = path.read_text()
        for phrase in ("projects status", "projects sync", "projects verify", "projects provision", "Project Store", "Feature Version", "Factory Feature", "payload sync", "adopt-project", "maintain-project", "current-state"):
            assert phrase not in text, f"{path.relative_to(ROOT)} still names {phrase}"


def test_retired_path_holding_only_ignored_cache_output_counts_as_absent(tmp_path):
    # A checkout that synced a removal keeps the removed module's caches; the path then exists but holds no source.
    retired = tmp_path / "sandboxes" / "sandbox" / "projects"
    (retired / "__pycache__").mkdir(parents=True)
    (retired / "__pycache__" / "__init__.cpython-312.pyc").write_bytes(b"\0")
    (retired / "__pycache__" / "service.cpython-312.pyc").write_bytes(b"\0")
    (retired / ".next" / "server").mkdir(parents=True)
    (retired / ".next" / "server" / "page.js").write_text("export {};\n")
    assert retired.exists(), "the stale caches keep the retired path on disk"
    assert surviving_sources(retired) == []
    assert_retired(retired)
    # A source module left under the retired path still counts as surviving.
    (retired / "legacy.py").write_text("VALUE = 1\n")
    assert surviving_sources(retired) == ["legacy.py"]
    with pytest.raises(AssertionError, match="legacy.py"):
        assert_retired(retired)


def test_current_skills_and_docs_include_the_retained_workflow_skills():
    listing = (ROOT / "docs/index.md").read_text()
    for name in ("create-project", "modify-project", "run-app", "run-project", "deploy-project", "create-pr", "report-bug", "agent-feedback", "detailed-questions"):
        assert f"`{name}`" in listing, f"docs/index.md does not list {name}"
    create_app_parser = scaffold_parser()
    help_text = create_app_parser.format_help()
    for removed in ("--provision-db", "--provision-s3"):
        assert removed not in help_text
    for kept in ("--github", "--deploy", "--resume"):
        assert kept in help_text


def test_control_plane_api_routes_match_openapi():
    openapi_routes = {
        (method.upper(), path)
        for path, item in web_app.openapi()["paths"].items()
        for method in item
    }
    section = CONTROL_PLANE_GUIDE.read_text().split("## API routes", 1)[1]
    documented = {
        (method.upper(), path)
        for method, path in re.findall(r"^\|\s*`([A-Z]+)`\s*\|\s*`([^`]+)`\s*\|", section, re.MULTILINE)
    }
    assert documented == openapi_routes, (
        f"Control plane API routes mismatch: missing={sorted(openapi_routes - documented)}, "
        f"extra={sorted(documented - openapi_routes)}"
    )
