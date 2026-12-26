"""Keep current user documentation aligned with executable public interfaces."""

from pathlib import Path
import json
import re
import shlex
import tomllib
from urllib.parse import unquote, urlsplit

import pytest
import yaml

from sandbox.app_deploy._cli import build_deploy_app_parser
from sandbox.caddy_deploy import build_caddy_parser
from sandbox.dashboard_deploy import (
    build_dashboard_deploy_parser,
    build_deployer_deploy_parser,
)
from sandbox.web import app as web_app
from sandbox.infra_deploy import create_parser as infra_parser
from sandbox.projects._cli import create_parser as projects_parser
from sandbox.projects._comparison import parse_report
from scripts.create_app import create_parser as scaffold_parser


ROOT = Path(__file__).resolve().parents[2]
CLI_REFERENCE = ROOT / "docs/guides/cli.md"
CONTROL_PLANE_GUIDE = ROOT / "docs/guides/control-plane.md"
CONNECTING_PROJECTS_GUIDE = ROOT / "docs/guides/connecting-projects.md"
ADOPT_PROJECT_SKILL = ROOT / "sandboxes/shared/skills/adopt-project/SKILL.md"
COMPARISON_REPORT_REFERENCE = ROOT / "sandboxes/shared/skills/adopt-project/comparison-report.md"
RUN_PROJECT_SKILL = ROOT / "sandboxes/shared/skills/run-project/SKILL.md"
REPORT_BUG_SKILL = ROOT / "sandboxes/shared/skills/report-bug/SKILL.md"
CURRENT_STATE_SKILL = ROOT / "sandboxes/shared/skills/current-state/SKILL.md"


@pytest.mark.parametrize(
    ("parser_factory", "start", "end"),
    [
        (infra_parser, "## Resource Plane & VPS", "## Database & Storage"),
        (build_dashboard_deploy_parser, "### `modal-sandbox infra dashboard`", "### `modal-sandbox infra deployer`"),
        (build_deployer_deploy_parser, "### `modal-sandbox infra deployer`", "## Database & Storage"),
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


@pytest.mark.parametrize("source", [CONNECTING_PROJECTS_GUIDE, ADOPT_PROJECT_SKILL])
def test_connecting_projects_commands_match_projects_cli_parser(source):
    """Parse fenced and inline CLI examples, including the skill's placeholder arguments."""
    document = source.read_text()
    parser = projects_parser()
    commands = set()
    examples = re.findall(r"`(modal-sandbox projects [^`\n]+)`", document)
    for block in re.findall(r"```bash\n(.*?)\n```", document, re.DOTALL):
        examples.extend(line.strip() for line in block.splitlines() if line.strip().startswith("modal-sandbox projects "))
    for example in examples:
        example = re.sub(r"<[^>]+>", "my-app", example)
        argv = shlex.split(example)[2:]
        commands.add(argv[0])
        parser.parse_args(argv)
    assert {"connect", "detect", "provision", "sync", "verify", "compare"} <= commands


def _compare_parser():
    return projects_parser().parse_args(["compare", "areas"]).compare_parser


def _compare_commands_and_flags():
    """The `projects compare` subcommands and flags the real parser accepts."""
    parser = _compare_parser()
    subparsers = next(action for action in parser._actions if hasattr(action, "choices") and action.choices)
    flags = {
        option
        for sub in subparsers.choices.values()
        for action in sub._actions
        for option in action.option_strings
        if option.startswith("--") and option != "--help"
    }
    return set(subparsers.choices), flags


@pytest.mark.parametrize("source", [CONNECTING_PROJECTS_GUIDE, ADOPT_PROJECT_SKILL, COMPARISON_REPORT_REFERENCE])
def test_comparison_docs_mention_only_compare_commands_and_flags_the_parser_accepts(source):
    commands, flags = _compare_commands_and_flags()
    assert commands == {"areas", "save", "show", "decide", "check", "file"}
    assert flags == {"--json", "--org", "--token", "--confirm", "--record-filed"}
    document = source.read_text()
    mentioned = re.findall(r"projects compare\s+([^\s`]+)", document)
    unknown = sorted({word for word in mentioned if word not in commands})
    assert not unknown, f"{source.name} mentions unknown `projects compare` subcommands: {unknown}"
    # Every flag on a line that runs a `projects compare` command must exist on the real parser.
    lines = [line for line in document.splitlines() if "projects compare" in line]
    unknown_flags = sorted({flag for line in lines for flag in re.findall(r"--[a-z][a-z0-9-]*", line)} - flags)
    assert not unknown_flags, f"{source.name} mentions unknown `projects compare` flags: {unknown_flags}"
    # The guide walks the operator through every command; the skill needs only the ones its path touches.
    required = {CONNECTING_PROJECTS_GUIDE: commands, ADOPT_PROJECT_SKILL: commands - {"show"}}.get(source, set())
    assert required <= set(mentioned), f"{source.name} never mentions {sorted(required - set(mentioned))}"
    if source is CONNECTING_PROJECTS_GUIDE:
        assert {"--confirm", "--record-filed"} <= set(re.findall(r"--[a-z][a-z0-9-]*", "\n".join(lines)))


def test_comparison_report_example_validates_with_the_real_parser():
    reference = COMPARISON_REPORT_REFERENCE.read_text()
    blocks = re.findall(r"```yaml\n(.*?)\n```", reference, re.DOTALL)
    assert len(blocks) == 1, "The reference holds exactly one complete example report."
    report = parse_report(yaml.safe_load(blocks[0]))
    assert {finding.verdict for finding in report.areas} == {"same", "factory-better", "project-better", "differs-equal"}
    assert report.proposals, "The example shows a proposal."
    assert {proposal.id for proposal in report.proposals} >= {"auth-revoke-sessions-on-password-change"}


def test_comparison_skill_states_the_rules_the_operator_relies_on():
    skill = ADOPT_PROJECT_SKILL.read_text()
    assert "(comparison-report.md)" in skill
    for phrase in (
        "never blocks Project Adoption",
        "declining a feature keeps the project's own implementation",
        "never copied",
        "The report is private",
        "Leave the project's product logic out",
        "A declined proposal is remembered",
        "--confirm <sha256>",
        "`modal-sandbox projects compare show <repo>` reports none stored",
    ):
        assert phrase in skill, f"adopt-project skill lost the Comparison rule: {phrase}"


def test_adopt_project_skill_follows_the_declared_workflow():
    from sandbox.projects._method import WORKFLOW_STEPS

    skill = ADOPT_PROJECT_SKILL.read_text()
    positions = []
    for step in WORKFLOW_STEPS:
        marker = f'{step["number"]}. **{step["title"]}**'
        assert marker in skill, f"adopt-project skill lost workflow step {marker}"
        positions.append(skill.index(marker))
    assert positions == sorted(positions), "adopt-project skill steps are out of order"

    for phrase in (
        "Mode: integration-only",
        "projects preview",
        "projects provision",
        "Never provision features the operator has not confirmed against the exact text",
    ):
        assert phrase in skill, f"adopt-project skill lost the guided-mode rule: {phrase}"


def test_shared_agent_skills_listing_matches_skill_files():
    listing = (ROOT / "docs/index.md").read_text()
    skill_dirs = (ROOT / "sandboxes/shared/skills")
    skill_names = {
        path.parent.name for path in skill_dirs.glob("*/SKILL.md")
    }
    missing = sorted(name for name in skill_names if f"`{name}`" not in listing)
    assert not missing, f"Shared Agent Skills missing from docs/index.md: {missing}"


def test_shared_skills_declare_the_instruction_contract():
    contract = json.loads((ROOT / "sandboxes/shared/skills/contract.json").read_text())
    skill_names = {path.parent.name for path in (ROOT / "sandboxes/shared/skills").glob("*/SKILL.md")}
    assert contract["contract"] == 1
    assert set(contract["skills"]) == skill_names, "contract.json and the skill folders disagree"
    missing = [
        name for name in sorted(skill_names)
        if "**Instruction contract: 1.**" not in (ROOT / "sandboxes/shared/skills" / name / "SKILL.md").read_text()
    ]
    assert not missing, f"shared skills do not name instruction contract 1: {missing}"



def test_current_docs_and_skills_use_the_project_adoption_names():
    current = [
        ROOT / "GLOSSARY.md",
        ROOT / "VISION.md",
        ROOT / "readme.md",
        ROOT / "docs/index.md",
        ROOT / "docs/guides/connecting-projects.md",
        ROOT / "docs/guides/cli.md",
        ROOT / "docs/guides/control-plane.md",
        ROOT / "dashboard/README.md",
    ]
    current.extend((ROOT / "sandboxes/shared/skills").glob("*/SKILL.md"))
    stale = [
        str(path.relative_to(ROOT))
        for path in current
        for name in ("connect-project", "run-org-app")
        if name in path.read_text()
    ]
    assert not stale, f"Current docs or skills still name a retired skill: {stale}"


def test_run_project_skill_has_the_sandbox_gates_and_local_environment_rules():
    skill = RUN_PROJECT_SKILL.read_text()
    for phrase in (
        "never launches a sandbox",
        "SANDBOX_NAME",
        "FACTORY_REPOSITORY_SANDBOX=1",
        "projects detect",
        "Project Store",
        "FACTORY_API_TOKEN",
        "GET /api/factory-test-user",
        "local-dev-login --prepare-env",
        "pull-repo-env",
        "report-bug",
    ):
        assert phrase in skill, f"run-project skill lost the rule: {phrase}"
    assert "Central Config Store" not in skill
    assert "RUN_ORG_APP_LOGIN_" not in skill, "run-project still names the retired login variables (ADR 0234)"


def test_current_state_skill_is_read_only_and_never_guesses_a_url():
    skill = CURRENT_STATE_SKILL.read_text()
    for phrase in (
        "name: current-state",
        "**Instruction contract: 1.**",
        "projects status",
        '"connected": true',
        "unknown",
        "signed-out",
        "1440x900",
        "390x844",
        "capture time",
        ".factory/current-state",
        "never starts one",
        "not Test Run artifacts",
        "report-bug",
    ):
        assert phrase in skill, f"current-state skill lost the rule: {phrase}"
    assert "Never try a guessed" in skill, "current-state skill lost the no-guess rule"
    assert "disable-model-invocation" not in skill, "current-state skill is not model-invoked"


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
        "failing command",
        "Owner:",
        "Never paste",
        "Should we modify the codebase?",
        "It never files an issue on its own",
        "Project sandboxes are refused",
    ):
        assert phrase in skill, f"report-bug skill lost the rule: {phrase}"


def test_adopt_project_tarball_example_uses_feature_distribution_templates():
    guide = CONNECTING_PROJECTS_GUIDE.read_text()
    registry = json.loads((ROOT / "app-template/features.json").read_text())
    distribution = registry["distribution"]
    web = registry["features"]["web"]
    tag = distribution["tagTemplate"].format(name="web", version=web["version"])
    asset = distribution["assetTemplate"].format(name="web", version=web["version"])
    expected = f'"@repo/web": "https://github.com/<distribution.repository>/releases/download/{tag}/{asset}"'
    assert expected in guide
    assert "`<distribution.repository>` with the config value" in guide

    package_name_rule = "{name} is the package directory under packages/"
    assert package_name_rule in registry["$comment"]
    assert "database feature uses db" in registry["$comment"]
    assert "`{name}` is the package directory under `packages/`" in guide
    assert "the `database` feature uses the `db` directory" in guide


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
        assert not (local_agents / name).exists(), (
            f"resource-plane/docs/agents/{name} duplicates a root-only agent template"
        )


def test_triage_labels_use_the_canonical_gate_vocabulary():
    triage = (ROOT / "docs/agents/triage-labels.md").read_text()
    for label in ("blocked", "needs-decision", "needs-operator", "only-live-verification", "ready-for-agent"):
        assert f"`{label}`" in triage, f"triage-labels.md does not name `{label}`"
    for relative in (
        "docs/agents/pending-work.md",
        ".agents/skills/create-pending-work/SKILL.md",
        ".agents/skills/complete-pending-work/SKILL.md",
        ".agents/skills/complete-live-verification/SKILL.md",
    ):
        assert "`blocked`" in (ROOT / relative).read_text(), f"{relative} does not name `blocked`"
    assert not (ROOT / ".agents/skills/next-issue").exists(), "next-issue was retired"
    agent_docs = [
        *(ROOT / ".agents/skills").rglob("*.md"),
        *(ROOT / "docs/agents").glob("*.md"),
        ROOT / "resource-plane/AGENTS.md",
        ROOT / "app-template/skills-starter/AGENTS.md",
    ]
    stale = [
        str(path.relative_to(ROOT))
        for path in agent_docs
        if any(retired in path.read_text() for retired in ("needs-info", "next-issue", "needs-live-verification"))
    ]
    assert not stale, f"stale label or retired skill names: {stale}"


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


def test_sandbox_detailed_questions_is_the_owner_skill_plus_the_contract_line():
    """Sandboxes install only sandboxes/shared/skills, so the owner is mirrored there (ADR 0243)."""
    owner = (ROOT / ".agents/skills/detailed-questions/SKILL.md").read_bytes()
    mirror = (ROOT / "sandboxes/shared/skills/detailed-questions/SKILL.md").read_bytes()
    marker = b"**Instruction contract: 1.**\n\n"
    assert mirror.count(marker) == 1, "the sandbox copy must state the instruction contract once"
    assert mirror.replace(marker, b"") == owner, (
        "sandboxes/shared/skills/detailed-questions drifted: copy the owner and keep the contract line"
    )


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
