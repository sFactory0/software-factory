"""The declared Project Adoption Workflow, its diagram, and the packaged `adopt-project` skill.

The Projects page and the skill are two clients of one method. This module is the one declaration
that the page renders and the documentation contract checks against the skill.
"""

from __future__ import annotations

import hashlib
from importlib.resources import files
from pathlib import Path

WORKFLOW_STEPS = (
    {
        "id": "connect",
        "number": 1,
        "title": "Connect",
        "summary": "Choose an existing repository and register it as a Factory Project.",
        "writes": "The project registration; it does not modify the repository.",
        "runs_in": "Dashboard or skill → Project API",
    },
    {
        "id": "detect",
        "number": 2,
        "title": "Detect",
        "summary": "Scan the default branch read-only for services evidenced by imported client libraries.",
        "writes": "Nothing.",
        "runs_in": "Project API reads GitHub",
    },
    {
        "id": "compare",
        "number": 3,
        "title": "Compare",
        "summary": "Run the Implementation Comparison: compare the project's own implementation with the factory's where they overlap.",
        "writes": "A private Comparison Report; a public issue only after exact-text approval.",
        "runs_in": "Skill + Project API; the operator decides",
    },
    {
        "id": "confirm",
        "number": 4,
        "title": "Confirm",
        "summary": "Choose features and the sign-up mode, then review the exact adoption text and its sha256.",
        "writes": "Nothing; it verifies the reviewed exact text and its sha256.",
        "runs_in": "Dashboard or skill → Project API",
    },
    {
        "id": "provision",
        "number": 5,
        "title": "Provision",
        "summary": "The Factory Host creates the approved Resource Plane resources.",
        "writes": "Staging Credentials in staging.env; it moves no data and never shows values.",
        "runs_in": "Project API → Factory Host",
    },
    {
        "id": "integrate",
        "number": 6,
        "title": "Integrate",
        "summary": "Install approved packages, sync payload, write glue, run checks, and open a pull request.",
        "writes": "The project branch; the manifest waits for verification.",
        "runs_in": "Integration sandbox or the current sandbox",
    },
    {
        "id": "verify",
        "number": 7,
        "title": "Verify",
        "summary": "After merge, check install, typecheck, build, payload, deploy, and health, then record the result.",
        "writes": "The Project Feature Manifest only on success; the Clean-Room Run is skipped.",
        "runs_in": "Operator machine, Factory Host, or factory-repository sandbox",
    },
)

WORKFLOW_DIAGRAM = """flowchart TB
  subgraph Page["Factory Dashboard /projects"]
    P1["Project form and actions<br/>connect · detect · confirm · provision"]
    P2["Bottom: How adoption works<br/>7-step table · this diagram · published skill"]
  end

  subgraph Sandbox["Development Sandbox"]
    S1["adopt-project skill<br/>guided conversation"]
    S2["Integration in the current sandbox"]
  end

  subgraph Shared["One shared behavior"]
    API["Project API<br/>validation · dependencies<br/>exact text · sha256 confirmation · provision"]
    REG["Project Adoption Workflow registry<br/>7 steps · diagram · skill Markdown"]
    DB[("factory.db<br/>Project Store")]
    HOST["Factory Host provisioning<br/>Resource Plane admin token stays here"]
  end

  P1 -->|"same actions as the skill"| API
  S1 -->|"same actions"| API
  P2 -->|"GET workflow, diagram, skill"| API
  API --> REG
  API --> DB
  API --> HOST
  API -.->|"Staging Credentials ciphertext"| DB
  API -.->|"File after exact-text approval"| GH["GitHub<br/>public factory issue"]
  P1 -->|"launch integration sandbox"| IS["Integration sandbox<br/>integration-only skill"]
  S1 --> S2
  IS --> S2
  S2 --> PR["Pull request"]
  PR --> V["verify after merge<br/>run where allowed, else exact handoff"]
"""

_SKILL_PATH = (
    Path(__file__).resolve().parents[2]
    / "shared"
    / "skills"
    / "adopt-project"
    / "SKILL.md"
)


def read_skill() -> str:
    """The same Markdown a Development Sandbox receives, from the installed `shared` package."""
    try:
        return (
            files("shared")
            .joinpath("skills/adopt-project/SKILL.md")
            .read_text(encoding="utf-8")
        )
    except (FileNotFoundError, ModuleNotFoundError, OSError):
        return _SKILL_PATH.read_text(encoding="utf-8")


def skill_payload() -> dict:
    markdown = read_skill()
    return {
        "markdown": markdown,
        "sha256": hashlib.sha256(markdown.encode("utf-8")).hexdigest(),
        "source_url": "https://github.com/YoungMahesh/software-factory/blob/main/sandboxes/shared/skills/adopt-project/SKILL.md",
    }


def workflow_payload() -> dict:
    return {"steps": list(WORKFLOW_STEPS), "diagram": WORKFLOW_DIAGRAM}
