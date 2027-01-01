# Software Factory

Toolkit for provisioning, managing, and snapshotting isolated Development Sandboxes on Modal or OpenShell, paired with stateful persistence infrastructure (PostgreSQL 16, SeaweedFS S3, and control console). Read [VISION.md](VISION.md) before design work or when a request pulls the factory in a new direction.

The subsystems (Sandbox Engine, Factory Dashboard, Resource Plane, Core Secrets Stack, App Template) are listed in [`system-map/entry-points.yaml`](system-map/entry-points.yaml).

## Find it before you search

- **Surfaces** (CLIs, APIs, MCP, workers, sandbox processes, Cloudflare, CI, compose stacks, web apps): [`system-map/entry-points.yaml`](system-map/entry-points.yaml).
- **Pages and components**: [`system-map/ui.yaml`](system-map/ui.yaml). **Logins and tokens**: [`system-map/auth.yaml`](system-map/auth.yaml).
- **Where state persists**: [`system-map/storage.yaml`](system-map/storage.yaml). **Where code runs**: [`system-map/runtimes.yaml`](system-map/runtimes.yaml). **Where a fact is declared once**: [`system-map/registries.yaml`](system-map/registries.yaml).
- **Credential names and who may hold each**: [`docs/reference/credentials.md`](docs/reference/credentials.md). Read it before you name or move a credential.
- **Terms and decisions**: [`GLOSSARY.md`](GLOSSARY.md), [`resource-plane/GLOSSARY.md`](resource-plane/GLOSSARY.md), [`docs/adr/index.md`](docs/adr/index.md). Read the ADRs for an area before you change it.
- **Environment facts inside a sandbox**: run `check-sf --context`, which is read-only ([AI tooling](docs/guides/ai-tooling.md#sandbox-orientation-report)). Unknown facts stay unknown: investigate them, do not infer them. After a snapshot, compare the recorded and resumed commits before you assume a worktree matches its launch revision.
- **Factory Host deployment, upgrades, Factory Backend host service, reservations, backup, restore or recovery**: [`docs/guides/deployment-backend.md`](docs/guides/deployment-backend.md). **Fresh Factory Host setup**: [order of steps](docs/guides/cli.md#fresh-factory-host-order).
- **Tests**: [`testing.md`](testing.md), before you create, change, review or remove one.
- **GitHub or Vercel integration, dashboard data refresh, background sync, hosting or proxy routes**: read [ADR 0199](docs/adr/0199-manual-external-data-refresh-and-direct-bulk-transfers.md) first.
- **External downloads**: [`downloads.yaml`](downloads.yaml) and [`docs/agents/downloads.md`](docs/agents/downloads.md). Run `python sandboxes/scripts/check_downloads.py --id <id>` before a large download.
- **Issues, triage, pending work and domain docs**: [`docs/agents/issue-tracker.md`](docs/agents/issue-tracker.md) (GitHub via `gh`), [`docs/agents/triage-labels.md`](docs/agents/triage-labels.md), [`docs/agents/pending-work.md`](docs/agents/pending-work.md), [`docs/agents/domain.md`](docs/agents/domain.md).
- **Pull requests**: [PR evidence policy](.agents/skills/pr/SKILL.md#pr-evidence-policy). **Modal SDK code**: [`.agents/skills/modal/SKILL.md`](.agents/skills/modal/SKILL.md). **Resource Plane**: [`resource-plane/AGENTS.md`](resource-plane/AGENTS.md). **App template skills**: `app-template/skills.json`.

## Verify

- Before you finalize, run `pnpm check` (ADR 0187): it selects the checks and test files your branch and working-tree changes reach, prints why each was selected, and widens uncertain impact instead of skipping. Use `pnpm check --all` for the complete run when the change is broad or the runner or shared configuration changed. `pnpm check <subsystem>` runs one subsystem in full; `pnpm check --list` shows each check, its tier and what the change selects. Reuse a passing verification result when a later follow-up changes only docs or screenshots and invalidates no code; run the affected docs check when a docs-only follow-up needs verification.
- A long `pnpm check` runs as a direct background command, or records its exit status in the same shell (`pnpm check ...; echo "EXIT=$?"`). Avoid `( ... ) &` wrappers for checks: the wrapper can report completion while the check still runs, and its log may end without an `EXIT=` line.
- Final message: name each on-demand check that ran with its result and time, and copy the run's `On-demand tests:` line. When none ran, say `On-demand tests: none (0s).` If selection widened to a subsystem or every check, say why.
- `pytest -n 0 sandboxes/tests/test_standards.py`: a focused serial Python run. Root `pytest` covers the sandbox Python suite only.
- `python -m sandbox.docgen --check`: generated blocks match their registries. Change the registry, then run `python -m sandbox.docgen`.
- System Map amendments: `python -m sandboxes.tests.system_map_validator.fixer --check` lists the amending ADRs that entries must cite; run it without `--check` to append them. On demand only, not a Developer Check.
- `modal-sandbox doctor credentials`: credential names and set or unset states, never values.
- `modal-sandbox --testing --repo software-factory` (target `${GH_ORG_NAME}/software-factory`): live sandbox check. Terminate the test sandboxes this run launched, right after it.
- Update [`readme.md`](readme.md) when CLI commands or flags, environment variables, subsystem structure, repository URLs or setup steps change, and [`docs/guides/cli.md`](docs/guides/cli.md) when CLI options change. Re-test each command you changed.

## Rules

- Never copy a Factory Host credential into a project's sandbox, repository or deployed runtime. Staged and Live deploys run only on the Factory Host or from an Admin Sandbox through the Factory Host.
- A Development Sandbox has four contexts that must not be conflated: the Sandbox Virtualenv and main checkout (`/root/software-factory`), the T3 Worktree a conversation edits, the image it was launched from, and the Factory Host.
- Access is not inherited. The Workstation Context (`/etc/factory/workstation.json`) states what a sandbox itself may reach. A credential the Dashboard delivered is a launch-time copy: refresh it in Factory Settings > Connections and relaunch.
- An agent terminates only a sandbox its own run launched, or one an approval names ([ADR 0250](docs/adr/0250-approvals-are-decisions-and-operator-steps-are-the-only-operator-actions.md), amending [ADR 0238](docs/adr/0238-agents-never-terminate-sandboxes-they-did-not-create.md)). Any other sandbox, including a pre-existing or unknown-creator one, is operator-only: the agent reports it and gives the operator the command.
- A problem that is likely to recur: investigate and decide routine fixes within authorized work (VISION principle 8; [ADR 0236](docs/adr/0236-routine-engineering-decisions-belong-to-agents.md)). Use the shared [decision authority](docs/agents/pending-work.md#decision-authority) boundary; record rationale and evidence, and escalate only consequential choices or explicitly reserved approvals. `complete-pending-work` deploys and verifies live only in its additive Phase 2 when invoked with `deploy`; without `deploy`, it never deploys ([ADR 0242](docs/adr/0242-complete-live-verification-deploys-and-verifies.md), [ADR 0252](docs/adr/0252-merge-complete-live-verification-into-complete-pending-work.md)). Operator questions use `detailed-questions` (principle 9); operator decisions are taken in the Factory Dashboard, not in a sandbox or at a command line (principle 11).
- Python: this repository runs no formatter over existing files. Apply focused patches (`git apply` or a string replacement), check `git diff --stat`, and restore a file a tool rewrote with `git checkout -- <file>`. New files may be written whole.
- Line budgets (ADR 0026 / ADR 0027): all repository Python `.py` files scanned by `get_repo_python_files` (production and tests; excluding `.git`, `.venv`, `venv`, `node_modules`, `__pycache__`, `.modal`, `resource-plane`) stay at or below 500 physical lines, and every `AGENTS.md` at or below 70 lines (`sandboxes/tests/test_standards.py`). Shell scripts, fixture data and `resource-plane/` are exempt from the Python budget; TypeScript/TSX line limits remain advisory with no automated enforcement or decomposition. Decompose into deep directory modules; never add shallow pass-through modules.
- Public links use `https://github.com/YoungMahesh/software-factory`. `sFactory0/software-factory` is the development repository where issues, PRs and changes land first.
- Workflows in `.github/workflows/` run only by `workflow_dispatch` (ADR 0179). The run that delivers a release or image is named in the PR evidence.
- Every PR follows the [PR evidence policy](.agents/skills/pr/SKILL.md#pr-evidence-policy). Use `pnpm`, not `npm`.
- Links from pages under `docs/` to root rendered policy docs (`GLOSSARY.md`, `testing.md`, `CONTRIBUTING.md`, `SECURITY.md`) target their `docs/reference/<name>.md` symlinks relative to the page (for example `../reference/glossary.md`), never `../../<root-doc>.md`; a relative link that escapes `docs/` resolves on disk but fails `zensical build --strict`.

## Delegation

All work runs in T3 Code threads. Children inherit the caller's model unless the operator or task names one; there is no factory-wide subagent model default (ADR 0155).

- Coordinate, and delegate the legwork: fan independent work out as parallel children (`isolation:"worktree"` when they write). Each brief names its ADRs and exit criterion. Do a trivial one-step task yourself, except in a Complete Pending Work run: there every code change, including a one-line review fix, goes to a writing child's PREPARE ([merge gate](docs/agents/pending-work.md#merge-gate)).
- Review each child's result against the code and its ADR before merging. The coordinator owns `VISION.md`, `GLOSSARY.md`, ADR numbers and merges.
- T3 Code supports nested delegation, allowed only when the brief explicitly authorizes it for a major task. Maximum depth is coordinator -> child -> grandchild; grandchildren never delegate, default to read-only research, review or tests, and write only in separate isolated worktrees that their first-level child integrates into its branch. Keep one PR owner per branch; grandchildren never merge, edit issues, open PRs or submit feedback. The cap is 3 active grandchildren per parent; the parent verifies their results before using them.
