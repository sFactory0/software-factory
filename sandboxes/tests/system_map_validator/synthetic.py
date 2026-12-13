"""A valid synthetic System Map and the repository it describes. Negative tests copy it and break one rule."""

from pathlib import Path
import copy

import yaml

ROOT_GLOSSARY = """# Fixture Software Factory

## Language

**Factory Backend**:
The shared backend for the Factory Dashboard and the Modal Sandbox CLI.
_Avoid_: Hosted Sandbox Control Plane, Factory Dashboard Backend

**Factory Dashboard**:
The primary browser interface for Development Sandboxes.
_Avoid_: Main Dashboard, Sandbox Web Dashboard

**Builder**:
The Factory Dashboard area for opening Builder Workspaces.

**Workspace Launcher**:
The control that starts a Builder Workspace.
_Avoid_: Builder

**Deployment Backend**:
The backend that deploys the Factory Backend and the dashboards.
_Avoid_: Deployer backend, Lock (unqualified)

**Deployment Dashboard**:
The browser interface to the Deployment Backend.
_Avoid_: Dashboard Deployer, deployer dashboard

**Modal Sandbox CLI**:
The command-line interface for Development Sandboxes.
_Avoid_: Sandbox runner, ADR (an architectural decision, not an operator Decision)

**App Template**:
The starter Next.js app that create-app copies into new projects.
"""

RESOURCE_PLANE_GLOSSARY = """# Resource Plane glossary

**Resource Plane**:
The factory subsystem for persistent application databases and object storage.
_Avoid_: Cluster, Database host
"""

ADRS = {
    "0010": ("factory-backend-owns-state", "# Factory Backend owns state\n\n**Status**: Accepted.\n"),
    "0020": ("dashboards-call-the-backend", "# Dashboards call the backend\n\n**Status**: Accepted.\n"),
    "0030": (
        "sandbox-naming",
        "# Sandbox naming\n\n**Status**: Accepted. **Amended by**: "
        "[ADR 0040](0040-naming-amendment.md#amendment-2026-12-08).\n",
    ),
    "0040": ("naming-amendment", "# Naming amendment\n\n**Status**: Accepted.\n"),
    "0050": (
        "routing",
        "# Routing\n\n**Status**: Accepted. The routing rule is amended by "
        "[ADR 0060](0060-routing-amendment.md) for new hosts.\n",
    ),
    "0060": ("routing-amendment", "# Routing amendment\n\n**Status**: Accepted.\n"),
}

SOURCES = {
    "pyproject.toml": (
        '[project]\nname = "fixture"\nversion = "0.0.0"\n\n'
        '[project.scripts]\nmodal-sandbox = "sandbox.main:main"\ncreate-app = "scripts.create_app:main"\n'
    ),
    "GLOSSARY.md": ROOT_GLOSSARY,
    "resource-plane/GLOSSARY.md": RESOURCE_PLANE_GLOSSARY,
    "sandboxes/sandbox/cli.py": "# fixture\n",
    "sandboxes/sandbox/web.py": "# fixture\n",
    "sandboxes/sandbox/store.py": "# fixture\n",
    "sandboxes/sandbox/registry.py": "# fixture\n",
    "docs/guides/cli.md": "# CLI\n",
    "docs/guides/control-plane.md": "# Control plane\n",
    "docs/guides/deployment-backend.md": "# Deployment Backend\n",
    "dashboard/README.md": "# Factory Dashboard\n",
    "resource-plane/README.md": "# Resource Plane\n",
    "deployment-backend/compose.yml": "services: {}\n",
    "dashboard/docker-compose.prod.yml": "services: {}\n",
    ".github/workflows/docs.yml": "on: workflow_dispatch\n",
    ".github/workflows/images.yml": "on: workflow_dispatch\n",
    "dashboard/apps/web/next.config.ts": "export default {};\n",
    "dashboard/apps/web/components/Button.tsx": "export {};\n",
    "dashboard-deployer/next.config.ts": "export default {};\n",
    "dashboard-deployer/components/Panel.tsx": "export {};\n",
    "resource-plane/apps/web/next.config.ts": "export default {};\n",
    "resource-plane/apps/web/components/Table.tsx": "export {};\n",
    "resource-plane/apps/web/mcp/server.ts": "export {};\n",
    "app-template/apps/web/base/next.config.ts": "export default {};\n",
}

MODEL = {
    "entry-points": {
        "section": "entry-points",
        "entries": [
            {
                "id": "modal-sandbox-cli",
                "name": "Modal Sandbox CLI",
                "kind": "cli",
                "summary": "Provisions and manages Development Sandboxes from a terminal.",
                "code": ["sandboxes/sandbox/cli.py"],
                "docs": ["docs/guides/cli.md"],
                "adrs": ["0010"],
                "terms": ["Modal Sandbox CLI"],
                "commands": ["modal-sandbox", "create-app"],
            },
            {
                "id": "factory-backend-api",
                "name": "Factory Backend API",
                "kind": "http-api",
                "summary": "Serves the Factory Dashboard over HTTP from the Factory Backend.",
                "code": ["sandboxes/sandbox/web.py"],
                "docs": ["docs/guides/control-plane.md"],
                "adrs": ["0010", "0020", "0050", "0060"],
                "terms": ["Factory Backend"],
                "related": ["modal-sandbox-cli"],
            },
            {
                "id": "deployment-backend-stack",
                "name": "Deployment Backend stack",
                "kind": "compose-stack",
                "summary": "Runs the Deployment Backend services on the Factory Host.",
                "code": ["deployment-backend/compose.yml"],
                "docs": ["docs/guides/deployment-backend.md"],
                "adrs": ["0010"],
                "terms": ["Deployment Backend"],
            },
            {
                "id": "factory-dashboard-stack",
                "name": "Factory Dashboard stack",
                "kind": "compose-stack",
                "summary": "Runs the production Factory Dashboard containers.",
                "code": ["dashboard/docker-compose.prod.yml"],
                "docs": ["dashboard/README.md"],
                "adrs": ["0020"],
                "terms": ["Factory Dashboard"],
            },
            {
                "id": "docs-workflow",
                "name": "Docs workflow",
                "kind": "ci-workflow",
                "summary": "Builds and publishes the documentation site.",
                "code": [".github/workflows/docs.yml"],
                "docs": ["docs/guides/cli.md"],
                "adrs": ["0010"],
                "terms": ["Factory Backend"],
            },
            {
                "id": "images-workflow",
                "name": "Images workflow",
                "kind": "ci-workflow",
                "summary": "Builds the container images the Deployment Backend pulls.",
                "code": [".github/workflows/images.yml"],
                "docs": ["docs/guides/deployment-backend.md"],
                "adrs": ["0010"],
                "terms": ["Deployment Backend"],
            },
            {
                "id": "factory-dashboard-app",
                "name": "Factory Dashboard app",
                "kind": "web-app",
                "summary": "The Next.js app behind the Factory Dashboard pages.",
                "code": ["dashboard/apps/web"],
                "docs": ["dashboard/README.md"],
                "adrs": ["0020"],
                "terms": ["Factory Dashboard"],
            },
            {
                "id": "deployment-dashboard-app",
                "name": "Deployment Dashboard app",
                "kind": "web-app",
                "summary": "The Next.js app that drives the Deployment Backend.",
                "code": ["dashboard-deployer"],
                "docs": ["docs/guides/deployment-backend.md"],
                "adrs": ["0010"],
                "terms": ["Deployment Dashboard"],
            },
            {
                "id": "resources-dashboard-app",
                "name": "Resources Dashboard app",
                "kind": "web-app",
                "summary": "The Next.js app for Resource Plane projects.",
                "code": ["resource-plane/apps/web"],
                "docs": ["resource-plane/README.md"],
                "adrs": ["0020"],
                "terms": ["Resource Plane"],
            },
            {
                "id": "app-template-web",
                "name": "App Template web app",
                "kind": "web-app",
                "summary": "The starter Next.js app that create-app copies.",
                "code": ["app-template/apps/web"],
                "docs": ["docs/guides/cli.md"],
                "adrs": ["0010"],
                "terms": ["App Template"],
            },
            {
                "id": "resource-plane-mcp",
                "name": "Resource Plane MCP server",
                "kind": "mcp",
                "summary": "Exposes Resource Plane tools over the Model Context Protocol.",
                "code": ["resource-plane/apps/web/mcp/server.ts"],
                "docs": ["resource-plane/README.md"],
                "adrs": ["0020"],
                "terms": ["Resource Plane"],
            },
        ],
    },
    "ui": {
        "section": "ui",
        "entries": [
            {
                "id": "factory-dashboard-components",
                "name": "Factory Dashboard components",
                "kind": "component-family",
                "summary": "Shared controls for the Factory Dashboard pages.",
                "code": ["dashboard/apps/web/components"],
                "docs": ["dashboard/README.md"],
                "adrs": ["0020"],
                "terms": ["Factory Dashboard"],
            },
            {
                "id": "deployment-dashboard-components",
                "name": "Deployment Dashboard components",
                "kind": "component-family",
                "summary": "Shared controls for the Deployment Dashboard pages.",
                "code": ["dashboard-deployer/components"],
                "docs": ["docs/guides/deployment-backend.md"],
                "adrs": ["0010"],
                "terms": ["Deployment Dashboard"],
            },
            {
                "id": "resources-dashboard-components",
                "name": "Resources Dashboard components",
                "kind": "component-family",
                "summary": "Shared controls for the Resource Plane console pages.",
                "code": ["resource-plane/apps/web/components"],
                "docs": ["resource-plane/README.md"],
                "adrs": ["0020"],
                "terms": ["Resource Plane"],
            },
        ],
    },
    "auth": {
        "section": "auth",
        "entries": [
            {
                "id": "factory-dashboard-basic-auth",
                "name": "Factory Dashboard basic auth",
                "kind": "basic-auth",
                "summary": "Shared Basic-auth login for the Factory Dashboard and its API.",
                "code": ["sandboxes/sandbox/web.py"],
                "docs": ["docs/guides/control-plane.md"],
                "adrs": ["0010"],
                "terms": ["Factory Dashboard"],
            },
        ],
    },
    "storage": {
        "section": "storage",
        "entries": [
            {
                "id": "factory-state-sqlite",
                "name": "Factory state database",
                "kind": "sqlite",
                "summary": "Keeps Factory Backend records in one SQLite file.",
                "code": ["sandboxes/sandbox/store.py"],
                "docs": ["docs/guides/control-plane.md"],
                "adrs": ["0010"],
                "terms": ["Factory Backend"],
                "related": ["factory-backend-api"],
            },
        ],
    },
    "runtimes": {
        "section": "runtimes",
        "entries": [
            {
                "id": "modal-sandbox-runtime",
                "name": "Modal sandbox runtime",
                "kind": "modal-runtime",
                "summary": "Runs Development Sandboxes as Modal sandboxes.",
                "code": ["sandboxes/sandbox/cli.py"],
                "docs": ["docs/guides/cli.md"],
                "adrs": ["0030", "0040"],
                "terms": ["Modal Sandbox CLI"],
            },
        ],
    },
    "registries": {
        "section": "registries",
        "entries": [
            {
                "id": "factory-recipe-registry",
                "name": "Factory recipe registry",
                "kind": "factory-registry",
                "summary": "Lists the recipes the Factory Backend can launch.",
                "code": ["sandboxes/sandbox/registry.py"],
                "docs": ["docs/guides/control-plane.md"],
                "adrs": ["0020"],
                "terms": ["Factory Backend"],
            },
        ],
    },
}


def valid_model():
    """A fresh copy of the valid System Map documents, one per section, ready to break."""
    return copy.deepcopy(MODEL)


def find_entry(model, entry_id):
    """The entry dict with this id, from whichever section holds it. Mutating it mutates the model."""
    for document in model.values():
        for entry in document["entries"]:
            if entry["id"] == entry_id:
                return entry
    raise KeyError(entry_id)


def drop_entry(model, entry_id):
    """Remove the entry with this id from the model."""
    for document in model.values():
        document["entries"] = [entry for entry in document["entries"] if entry["id"] != entry_id]


def build_tree(root, model=None):
    """Write the repository sources, ADRs and the six System Map files for `model` (default: the valid map)."""
    for relative, text in SOURCES.items():
        _write(root / relative, text)
    for number, (slug, text) in ADRS.items():
        _write(root / f"docs/adr/{number}-{slug}.md", text)
    for section, document in (valid_model() if model is None else model).items():
        dumped = yaml.safe_dump(document, sort_keys=False, allow_unicode=True)
        _write(root / "system-map" / f"{section}.yaml", dumped)
    return root


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
