# Contributing to Software Factory

Thank you for your interest in contributing to Software Factory! We welcome contributions to improve the developer experience, expand agent tooling support, and streamline cloud execution environments on Modal.

---

## 1. Development Setup

### Prerequisites

- Python 3.11+
- [Modal CLI](https://modal.com/docs/guide) installed and authenticated (`modal setup`)
- Git

### Initializing the Workspace

Clone the repository and set up a virtual environment:

```bash
git clone https://github.com/YoungMahesh/software-factory.git
cd software-factory

python3 -m venv .venv
source .venv/bin/activate

# Install the package, test tools, and documentation dependencies:
python -m pip install -r requirements.txt
```

Verify your installation:

```bash
modal-sandbox --help
```

### Local Factory

`pnpm install` and `pnpm run dev` from the repository root start a **Local Factory**: the Factory Backend on `127.0.0.1:8000` and the Factory Dashboard on `127.0.0.1:3000`, with state in `~/.software-factory/` (override with `FACTORY_DATA_DIR`) and a generated login printed at startup. It needs Python 3.11+, Node.js 20+, pnpm 10.31.0, and Git, and no `.env`. Launching Development Sandboxes still needs a Modal Profile, which you add in the browser. `pnpm run dev -- --doctor` prints the tool report without starting anything, and `pnpm run dev:resources` starts the Resource Plane console. See [Local development](https://github.com/YoungMahesh/software-factory#local-development).

---

## 2. Configuration

For a Local Factory, run `pnpm run dev` and configure Connections and Provider Sign-ins in the browser; no `.env` is needed. For a Factory Host deployment, copy `.env.example` to `.env` and fill only the Bootstrap Configuration. Its SSH and deployment credentials stay outside the browser. Runtime settings are authoritative in `factory.db` once imported or saved.

Direct `modal-sandbox` launches are contributor-only and keep their environment configuration; see [local development variables](https://github.com/YoungMahesh/software-factory/blob/main/docs/reference/environment.md#local-development-and-migration-seeds). Never commit `.env`, state databases, private keys or Credentials Transfer files.

---

## 3. Code Standards & Architectural Rules

To maintain long-term maintainability and readability, every contributor and agent must uphold the following codebase standards:

### Universal File Line Budget (ADR 0026 / ADR 0027 / AGENTS.md)

- **Strict Limit**: Every repository Python `.py` file scanned by `get_repo_python_files` (production and test files alike; excluding `.git`, `.venv`, `venv`, `node_modules`, `__pycache__`, `.modal`, and `resource-plane`) must **not exceed 500 physical lines** (`wc -l`), and every `AGENTS.md` must stay at or below 70 physical lines.
- **Enforcement**: Validated automatically by `sandboxes/tests/test_standards.py`.
- **Decomposition Pattern**: When a module approaches 500 lines, decompose it into a deep directory module with internal private helpers behind a concise public interface (`__init__.py`). Do not introduce shallow or pass-through abstractions.
- **Exemptions and advisory limits**: Shell scripts (`.sh`), external static fixtures, environment templates, and `resource-plane/` are exempt from the Python budget. TypeScript/TSX line limits remain advisory: there is no automated TS/TSX enforcement or decomposition.

### Deep Module Boundaries

Modules should have small, simple interfaces that hide complex internal mechanisms (e.g. `sandbox.launcher.launch_sandbox` handles image resolution, credential binding, network configuration, and volume mounts behind a clean dataclass interface).

### Hermetic Unit Tests

Follow the [testing policy](testing.md#keep-tests-isolated-and-parallel-safe) for unit-test isolation, external adapters, and integration requirements.

---

## 4. Testing Your Changes

Read and follow [testing.md](testing.md) when designing, changing, or reviewing tests. It defines when coverage is useful, how to choose a test seam, and how to preserve security and integration checks while controlling runtime. Before submitting a Pull Request, run the affected checks for your change ([ADR 0187](https://github.com/YoungMahesh/software-factory/blob/main/docs/adr/0187-developer-checks-and-prepared-test-run-builds.md)):

```bash
# Affected: checks and test files the branch's changes reach (against origin/main; --base REF changes it):
pnpm check

# Complete run, every check once, for a broad or uncertain change (shared config, the check runner):
pnpm check --all

# Restrict affected selection to one tier (both are included by default):
pnpm check --regular
pnpm check --on-demand

# While you work, one subsystem in full, or the declared checks and their missing prerequisites:
pnpm check dashboard
pnpm check --list

# Run standards check and line budget ratchet alone, serially:
pytest -n 0 sandboxes/tests/test_standards.py
```

`pnpm check` prints the files or chains that selected each check, narrows Python and `scripts/` Node checks to affected test files, and widens a changed code file with no reached dependent test to its subsystem (or an unowned file to every check). Agent-skill Markdown under `.agents/skills/` runs `docs:agent-skills` instead of every check. The complete run (`pnpm check --all`) includes the Docker and native T3 integration checks when those tools are installed; a skipped test makes the check incomplete, not passed. `requirements.txt` includes `pytest-xdist`. The sandbox suite inside `pnpm check` uses four parallel workers, except the native T3 section runs serially (`-n 0`) because its real T3 servers contend under parallel workers; `pytest -n 0` runs serially for debugging, and `-n 2` lowers the worker count. Each step and preparation is bounded by a timeout that terminates its process group on timeout or cancellation. Complete checks and Next.js builds are supported on Docker Cloud `medium` (4 CPU / 8 GiB), the built-in launch default; `small` (2 CPU / 4 GiB) can OOM-kill builds (exit 137), and all named sizes remain selectable with `--docker-size` and in Host Defaults. Focused tests usually start faster with `-n 0`.

The manually dispatched docs CI workflow installs the documentation extras and runs the site build and reference contract checks, so missing Zensical cannot silently skip the build there.

All tests must pass cleanly without regressions.

---

## 5. Live Sandbox Verification (Optional)

If your changes alter container startup routines, base image definition, or SSH connectivity, verify against the minimal testing baseline:

```bash
# Verify against the canonical test fixture repository:
modal-sandbox --testing --repo software-factory

# Or test a standalone clean sandbox:
modal-sandbox --name test-verify-box
```

> [!IMPORTANT]
> Ensure any live test sandboxes are terminated immediately after verification to prevent unnecessary cloud resource consumption:
> ```bash
> python sandboxes/scripts/manage_sandboxes.py --all-apps --terminate <sandbox-id>
> ```

---

## 6. Pull Request Guidelines

1. **Branching**: Create feature branches from `main` using descriptive names (e.g., `feat/add-provider-x`, `fix/ssh-config-parsing`).
2. **Commit Messages**: Use conventional commits (e.g., `feat:`, `fix:`, `docs:`, `refactor:`, `test:`).
3. **Architecture Decisions**: If introducing architectural changes, new dependencies, or irreversible trade-offs, record an Architecture Decision Record under `docs/adr/` following the existing format.
4. **Documentation**: Keep `readme.md`, `GLOSSARY.md`, and inline docstrings updated alongside code modifications. Files under `docs/research/` are dated records, not current guidance; update the owning guide or ADR instead.
5. **PR evidence**: Follow the [PR evidence policy](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/pr/SKILL.md#pr-evidence-policy) for UI screenshots, Before/After code logic flowcharts, and missing-evidence notes in every PR.

## Subsystem development

Install JavaScript dependencies with `pnpm install` from the monorepo root.

- **Factory Dashboard (`dashboard/`)**: Run it together with the Factory Backend using `pnpm run dev` from the repository root, or alone with `pnpm --dir dashboard dev` (requires `SANDBOX_CONTROL_PLANE_URL`, `WEB_UI_USERNAME`, and `WEB_UI_PASSWORD`). Validate with `pnpm --dir dashboard test`, `pnpm --dir dashboard typecheck`, and `pnpm --dir dashboard build`. See `dashboard/README.md`.
- **Resource Plane (`resource-plane/`)**: Run local development with `pnpm run dev:resources` from the repository root (or `pnpm --dir resource-plane dev`); configure `WEB_UI_USERNAME`, `WEB_UI_PASSWORD`, and `ADMIN_TOKEN` in `resource-plane/apps/web/.env.local` and Docker access as described in `resource-plane/README.md`. Run its tests with `pnpm --dir resource-plane test`. Run the dev runner's own tests with `pnpm run test:dev`.

`app-template/` is a blueprint excluded from this workspace. Generate a temporary app with `create-app` to run its app commands. The root Python requirements include documentation tools; runtime-only installations can still use `python -m pip install -e .`.

Keep current guides aligned with CLI parsers, environment resolution, MCP registrations, and startup behavior. Historical ADRs describe past decisions and should retain their context; current guides should link to later amendments when behavior has changed.
