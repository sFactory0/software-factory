# Developer Checks Run Through One Declared Entry Point, and Test Runs Reuse Prepared Dashboard Builds

**Status**: Accepted; implementation present; amended 2026-12-20 (bounded step and preparation timeouts with process-group cleanup, serial native T3 checks, and Docker Cloud `medium` as the supported/default size for complete checks and builds). Builds on [ADR 0183](0183-test-runs-execute-on-a-dedicated-testing-worker.md) (Test Run isolation, reports, cancellation and the single active run stay as decided), [ADR 0131](0131-local-factory.md) (the dev runner's Node tests keep their place) and [ADR 0179](0179-github-workflows-run-only-by-manual-dispatch.md) (the App Template check mirrors the manually dispatched workflow's commands without running the workflow). **Amended by [ADR 0225](0225-retire-automations-and-testing-from-the-core-factory-stack.md)** and by [ADR 0243](0243-one-owner-per-agent-skill-rule-and-mechanical-skill-checks.md) (the agent-skill check's scope). **Amended by [ADR 0246](0246-remove-project-adoption-and-factory-feature-ownership.md)** — the App Template release-tag preparation and its npm 11 prerequisite are removed; the historical decision text stays as written.

Verification had several entry points that a developer had to remember: `pytest`, `pnpm run test:dev` (whose tests the sandbox suite already ran), the dashboard and Deployment Dashboard scripts, and App Template steps that lived only in a workflow file. A missing tool either skipped a check silently or failed it late, and a skipped test looked like a pass. A Test Run started `next dev` and waited for each route to compile before its journey could begin.

## Decisions

1. **One declared list of developer checks.** `pnpm check` runs every required automated check. `pnpm check <subsystem>` runs a focused subset, and `pnpm check --list` shows the declared checks, what covers them and whether their prerequisites are present. The declarations live in `scripts/checks/registry.mjs`, and each check runs the existing tool (pytest, `node --test`, the package scripts, Zensical, the App Template package scripts). The check runner adds no test framework.
2. **Each check runs once.** A check can name the check that already runs its tests (`coveredBy`). In a complete run it reports `covered` and does not execute. The sandbox Python suite runs the Node tests of `scripts/*/*.test.mjs` and the documentation contracts, so those are covered by it. A subsystem name always runs that subsystem's checks.
3. **A check that cannot give evidence is incomplete, not passed.** A declared prerequisite that is missing (Docker, pnpm 12.25.1, npm 11, the `.venv`, installed dependencies) makes the check `incomplete` without running its commands. So does a test that the run reported as skipped, because a skipped test is missing evidence. A failing step makes the check `failed`. The exit status is 0 for passed, 1 for failed and 2 for incomplete.
4. **App Template verification is part of the complete run.** The packages (`web`, `db`, `auth`, `styling`, `storage`) and the integration suite run with `REQUIRE_DOCKER_INTEGRATION=1`, as `.github/workflows/app-template-packages.yml` does, with the `.venv` first on `PATH` for the factory CLI.
5. **The sandbox step runs in a controlled environment.** `TZ` and `DEFAULT_TIMEZONE` are removed for that step, because the suite's default-timezone contract depends on them. An operator's zone can no longer turn that test into a skip.
6. **A Test Run checks its prerequisites before it changes anything.** The execution preflight reports every unmet prerequisite in one message (the GitHub token, the OpenCode sign-in, the Python environment, dashboard dependencies, ffmpeg, Chromium and the automation base image) before the fixture or an Issue is touched.
7. **The Test Run's dashboard is a prepared production build.** The build lives in `dashboard/apps/web/.next-prepared/<key>`. Its key is a fingerprint of the dashboard's inputs, the installed Next.js version, the Node version and every `NEXT_PUBLIC_` value. An unchanged key reuses the build. A new key builds again and removes the builds it replaces. Each checkout builds one dashboard at a time, under a lock file. The server is the standalone server that the Factory Host image runs. Every run still gets a fresh data directory, database, ports and logs.
8. **Reports separate the time spent.** A report's `preparation` says whether the build was `reused` or `built`. Its `timings` give `preflight_ms`, `setup_ms`, `execution_ms`, `cleanup_ms` and `total_ms`. Stage ids are unchanged, so the Backend's registry in `sandboxes/sandbox/testing/_registry.py` needs no change.

## Alternatives

- **Run Test Runs against the persistent Staging Factory.** Deferred. Shared settings, shared test history and cleanup would need new rules. [ADR 0184](0184-a-staging-factory-runs-beside-the-live-factory.md) keeps the staging stack separate, and that remains so.
- **Keep the prepared builds in a cache directory outside the app.** Rejected: Next.js requires `distDir` to stay inside the project. The builds therefore live in a gitignored subdirectory of the app, apart from its `.next`, which a running dev server uses.
- **A numerical speed target.** Deferred until a baseline exists. The live timings are recorded so that a comparison can be made.

## Contract

- `pnpm check` output lists each check as `PASS`, `FAIL`, `INCOMPLETE` or `COVERED`, with its reason. Each check's log is written to `.cache/checks/`.
- A Test Run's build is `dashboard/apps/web/.next-prepared/<key>/` with a `prepared.json` marker. A build without its marker, or with a different key, is never reused. A failed build leaves nothing behind. The `next-env.d.ts` and `tsconfig.json` changes that `next build` makes for a custom directory are reverted after the build.
- The execution preflight refuses a run before the fixture is touched and names every unmet prerequisite.

## Consequences

- One command runs the complete verification, and a focused command runs one subsystem. A complete run takes longer than a focused one, and it needs Docker and pnpm 12.25.1 to pass the App Template part.
- A machine without those tools gets an **incomplete** result that names what is missing, never a pass.
- A prepared build occupies about 260 MB in the checkout until it is replaced. Deleting `.next-prepared` is always safe.
- A Test Run's dashboard is the production standalone build, not `next dev`. The journey now exercises the code that the Factory Host serves, which is the intent, but it is a change for anyone who relied on dev-only behaviour.
- Live Test Runs still consume GitHub and model quota, as ADR 0183 records.

## Verification

Measured on the working tree of this change, before any commit:

- `node --test scripts/checks/*.test.mjs`: 18 passed. One of them checks that only the App Template steps put the pnpm 12 shim first on PATH.
- `pnpm check` (complete), with the operator's default PATH and no pnpm 12 on it: 11 passed, 0 failed, 1 covered. Verdict: passed.
  - `sandboxes:pytest` passed in 208 s: 4388 tests passed, including the dev runner's Node tests and the documentation contracts.
  - `docs:build` (strict), `dashboard:test` (84 files, 819 tests), `dashboard:typecheck`, `dashboard:build`, and the Deployment Dashboard's test, typecheck and build all passed.
  - `resource-plane:test` passed: 151 of 153 tests passed and 2 are skipped by design. Those two are live-environment tests that need `DATABASE_URL` and a running SeaweedFS.
  - `app-template:packages` passed in 84 s and `app-template:integration` passed in 306 s (41 tests in 5 files). Both run pnpm 12.25.1 through the shim `scripts/checks/pnpm12/pnpm`, which is first on PATH for these steps only.
- Two resource-plane fixes made the suite pass, both in code this branch had not otherwise touched:
  - `services/databases.ts` returns the record's stored port when it is set, and `FALLBACK_POSTGRES_PORT` (54320) only when it is not. Before, a stored 5432 was replaced by 54320, which the tests did not expect. Rows stored with 5432 while Postgres ran on 54320 would now show 5432; this was not checked against operator data.
  - `tests/bootstrap.test.ts` creates `resource-plane/apps/web/.scratch` before its `mkdtemp` calls. The directory is not tracked, so a fresh checkout lacked it.
  - The resource-plane suite now runs through `apps/web/scripts/run-isolated-tests.mjs`. Its Docker-backed tests used the fixed names `resources-postgres` and `resources-seaweedfs`, and bootstrap removes containers with those names, so a run could disturb a Resource Plane on the same machine. The run now uses its own `rp-test-*` prefix and a temporary data directory, and removes only the containers it named. The legacy `neon-*` containers are removed only under the default prefix. Checked with three sentinel containers named `resources-postgres`, `resources-seaweedfs` and `neon-postgres` running: the suite passed (151 of 153, 2 skipped by design), all three sentinels survived, and no `rp-test-*` container or `.data` directory was left.
- A real prepared build of the dashboard: the first call built it in about 25 s; the second call reused it without running `next build`. Its standalone server started through the suite's own start helper and answered `/api/health`, `/testing`, and an authenticated automation route.

Not verified here: a live Test Run. The GitHub fixture, the OpenCode sign-in, the automation base image, Chromium and ffmpeg are operator resources. The time a prepared build saves is measured only as build versus reuse in the run above, not as a Test Run's total.

## Amendment (2026-12-14): anonymous Docker pulls, and frozen tests named in the output

- The Docker steps (the sandbox suite, and the App Template packages and integration steps) run with `DOCKER_CONFIG` set to `.cache/checks/docker-anonymous`, an empty Docker configuration that the runner creates. Public image pulls are then anonymous, and the operator's Docker login cannot change a result. This extends decision 5.
- While the Clean-Room Run is frozen ([ADR 0144](0144-a-factory-project-carries-a-portable-core-and-runs-without-the-factory.md) amendment), the sandbox suite leaves `sandboxes/tests/test_projects/test_clean_room_docker.py` out by name (`FROZEN_TESTS` in `scripts/checks/registry.mjs`). The check log and output name each excluded file. An exclusion is not a skip, so decision 3 still holds.

## Amendment (2026-12-14): regular, on-demand and complete tiers

Testing time grew with every check run in every change. Each declared check now has one of two tiers, and a run chooses which tiers it executes.

1. **Regular tier** (`pnpm check --regular`). Inexpensive logic, contract checks and typechecks, with a one-minute target on a prepared sandbox. Credentials Transfer security tests stay here ([testing policy](https://github.com/YoungMahesh/software-factory/blob/main/testing.md), "Preserve expensive contracts"). The sandbox suite excludes the pytest markers `native_t3` and `docker_daemon`, so the regular run and the on-demand sections partition the suite.
2. **On-demand tier** (`pnpm check --on-demand`). Docker services, application builds, fresh image installs, native T3 journeys and the App Template packaging run section by section. Each on-demand check declares `paths`. A changed file (from the branch against `origin/main`, or `--base`) selects every on-demand check whose paths contain it. A file that no check claims selects the on-demand checks of its subsystem, since a shared module could reach them. A file in the shared list (`package.json`, the lockfile, `pyproject.toml`, `scripts/check.mjs`, `scripts/checks/`) selects them all. A file outside every subsystem is listed as not covered, so the author decides whether the complete check is needed. Named on-demand checks run whether or not the change touched them.
3. **Complete run** (`pnpm check`). Every check, each run once. It remains the required verification for a broad or uncertain change. Before finalizing an ordinary change, the author runs `pnpm check --regular --on-demand`.
4. **Bounded parallelism.** Checks run up to `--jobs` at once (default the CPU count, at most 4). Checks that share a `group` run in turn: the sandbox suite (its regular run and every section), the Factory Dashboard, the Deployment Dashboard, the App Template packages and integration suite (which rebuild shared packages), and a `docker` group that holds every check requiring Docker. The `docker` group exists because the first complete run with overlapping Docker checks failed `app-template:integration`: a SeaweedFS container became unhealthy during the suite's restart step while the Resource Plane and shipped-image checks were starting containers on the same four CPUs. The failure was not reproduced in isolation; the rerun below is the evidence. A third run showed a second overlap: the sandbox suite's environment fingerprint walks `app-template/packages/*/dist` while `app-template:packages` rebuilds it, and a file vanished between listing and `stat`. Every sandbox check therefore also holds the `app-template` group, so the two never run together. The cost: when both are selected, one chain waits for the other, which lengthens the complete run.
5. **Reports.** A run prints a `Regular tests:` line and an `On-demand tests:` line. The on-demand line names each check that ran with its time and elapsed time for the tier, or says `On-demand tests: none (0s).`. It also names any required on-demand check that did not run, with the reason. Elapsed time (first start to last finish) and summed check time are reported separately.

Measured on this sandbox (4 CPUs; the kernel reports about 3.6 GB of memory):

- `pnpm check --regular` passed. The sandbox suite took **144 s** of wall time (4 workers, 4,956 tests), dashboard tests 24 s, dashboard typecheck 15 s, Deployment Dashboard tests and typecheck 1 s and 6 s. Elapsed regular time was 144 s, against a 60 s target. **The one-minute target is not met.** The remaining regular Python tests total about 470 test-seconds; the largest are Credentials Transfer (82 s), Drive backup (62 s), T3 usage slim and harness (about 30 s), App ownership (36 s), Apps coordination (25 s) and state backup (23 s).
- Moving the native T3 and Docker tests out of the regular run removed about 124 test-seconds of 597 recorded (4,966 tests in 166 s before the split).

Alternatives:

- **Move Credentials Transfer and backup encryption to on-demand.** Rejected for Credentials Transfer by the testing policy. The backup encryption tests are a separate decision, and are the next lever if the one-minute target must hold.
- **Narrow on-demand sections by import analysis.** Deferred. Declared paths are explicit and conservative.

- The complete run (`pnpm check`) on the final state passed: 13 passed, 0 failed, 1 covered, exit 0. Wall time was **556 s**. Its regular tier ran in 184 s (the sandbox suite shares the CPUs with the dashboard checks), and its eight on-demand checks took 436 s summed. The wall time exceeds the summed on-demand time because the sandbox checks and the App Template checks share the `app-template` group and cannot overlap. The serial runner before this amendment took 691 s on the same checks.
- The Python split keeps the suite whole: 4,956 regular tests passed, plus 9 `native_t3` and 1 `docker_daemon` test, which is the same 4,966 tests as before the split.
- Three complete runs failed before the final one: run 1 on overlapping Docker checks, run 2 on a broken link in this amendment that the strict docs build rejected, and run 3 on the sandbox suite and the App Template build running at once. The first and third were fixed with resource groups, not by rerunning, and the second by correcting the link.

Consequences: the agent's finalize step is `pnpm check --regular --on-demand`, not the complete run. A branch that touches the runner, its registry or shared configuration selects every on-demand check, so the on-demand time is large for those changes.

## Amendment (2026-12-15): affected checks by default

Even after the tier split, the regular tier still ran every regular check on every change: the recorded baseline was 144 s against the 60 s target, and the complete run was 556 s. The regular tier is now selected from the change as well, and the complete suite is explicit.

1. **Affected run by default** (`pnpm check`). The runner compares the branch and working tree, including staged, unstaged and untracked files, against the merge base with `origin/main` (`--base REF` changes it). It builds a reference graph (`scripts/checks/graph.mjs`) from the repository files and follows it forward to dependents and backward to tests:
   - Python imports and exact dotted module targets in strings; Node relative imports.
   - Repository paths in string literals and `/` or `join` chains, including chains rooted at module-level `Path(__file__)` path variables. Directory literals in production code are ignored so an API path fragment such as `"sandboxes/"` does not link unrelated tests; tests and their support files may name directories directly.
   - `conftest.py` ancestors for each Python test. A conftest change reaches the tests it applies to, but a module imported *by* conftest does not automatically reach every test through it.
   - Declared reads (`DECLARED_READS` in `scripts/checks/registry.mjs`) for repository-wide scans that no literal shows: the standards ratchet, the System Map validator, Compose files and pnpm lockfiles. Patterns are exact paths, directory prefixes, `.` for the whole repository, or `*`/`**` globs.
   - Transitive dependents propagate through module names and exact paths, not through ancestor directories, so a test under `sandboxes/` does not make every file that reads `sandboxes/` depend on that test.
2. **Test-file narrowing**. Selectable checks declare `unitTests` and narrow to the reached test files: Python tests map to the regular check or to the on-demand section whose marker they use (a marker on only some tests keeps the file in the regular run too); `scripts/*/*.test.mjs` files narrow `scripts:node-tests`. Checks without `unitTests` declare `paths` and run whole when a changed file falls under one of them: Factory Dashboard and Deployment Dashboard tests, typechecks and builds, the documentation build, the Resource Plane suite, and the App Template packages and integration suite. Typechecks and builds therefore remain whole-project checks within an affected project. Frozen tests stay excluded.
3. **Conservative widening; no silent skips**. Shared configuration (`SHARED_PATHS`) selects every check in full. A changed code file whose scanned references reach no test widens to every check of its subsystem; a changed Python `__init__.py` widens its sandbox subsystem because package importers may depend on it indirectly. A file outside every subsystem that reaches no specific test (including directory sweeps and declared reads) widens to every check. Tests that read a whole directory or use declared reads do not count as the specific dependent that suppresses widening. Reached directory-sweep tests still run alongside a widened selection.
4. **Commands and reports**. `pnpm check --all` is the complete run: every check, each run once. `pnpm check --regular` and `pnpm check --on-demand` restrict affected selection to one tier; combining both equals the default. Naming a subsystem or check id still runs the named checks in full (`focused`). `pnpm check --list` shows each check's tier, selection suite or paths, prerequisites, and what the current change selects. The affected run prints every selected check, the file chain or condition that selected it, any widening, shared changes and unowned files, followed by the existing `Regular tests:` and `On-demand tests:` lines.
5. **Coverage is reported only when the covering tests run**. A covered check is skipped in affected mode only when its covering check is selected in that run and either runs whole or includes every test named in the new `coverageTests` list. `scripts:node-tests` is covered by `sandboxes:pytest` only when `sandboxes/tests/test_dev_runner.py`, which runs every script Node test, is among the selected pytest files; otherwise `scripts:node-tests` runs its narrowed file list directly. Complete runs keep the existing `coveredBy` rule.
6. **Security tests follow the same rule**. Credentials Transfer encryption and roundtrip tests run whenever their implementation, dependencies or contracts are affected, and always in `pnpm check --all`. This revises the every-change rule in the testing policy.

Alternatives:

- **Keep an always-running regular tier.** Rejected: the recorded 144 s regular baseline persisted for every change, which was the original complaint.
- **Use import analysis alone.** Rejected: it misses conftest fixtures, test support modules, declared repository walks, cross-language path contracts (for example Python tests checking dashboard stylesheets) and data files.
- **Run the complete suite when a change is uncertain.** Kept only for unowned files and shared configuration; subsystem widening keeps an unreferenced sandbox file from forcing the App Template and dashboard builds.
- **Silently treat an unreferenced file as no tests needed.** Rejected by the widening rules above.

Consequences: affected selection adds roughly 0.5 s for the reference graph on this repository before checks start. The finalize command is `pnpm check`; broad or runner/config changes use `pnpm check --all` or a named subsystem. A branch that touches the runner, its registry or shared configuration still selects every check in full, as the rule above requires. Dependency discovery is best-effort text scanning; the widening rules bound its gaps instead of claiming completeness.

Verification (2026-12-15):

- `node --test scripts/checks/*.test.mjs`: 55 passed, including synthetic selection tests for transitive imports, conftest and support files, declared reads, cross-language path literals, consumer selection, widening, package initializers, Node narrowing and coverage confirmation, plus real-registry checks for dashboard, docs, backend, scripts and shared changes.
- `node --test scripts/checks/*.test.mjs scripts/dev/*.test.mjs`: 99 passed in 3.3 s.
- Focused contract run (`pytest -n 0` on the documentation contracts, standards, System Map and dev-runner tests): 99 passed in 8.4 s.
- `pnpm check dashboard` (focused): 3 passed (tests 10 s, typecheck 9 s, build 22 s).
- A temporary worktree with one changed documentation guide selected 3 of 14 checks: `docs:build` whole, three Python test files and one Node test file. The graph build took about 0.5 s per selection on this checkout.
- Complete run `pnpm check --all`: 13 passed, 0 failed, 0 incomplete, 1 covered. The sandbox regular suite passed in 98 s, native T3 in 46 s, the shipped image in 10 s, docs in 4 s, Factory Dashboard test/typecheck/build in 10/13/6 s, Deployment Dashboard in 1/5/14 s, Resource Plane in 35 s, App Template packages in 85 s and integration in 210 s.

## Amendment (2026-12-18): preparations, and the App Template release tags

A check may declare `prepare` steps. The runner runs them before the check's steps, in the check's log. A preparation that exits non-zero makes the check `incomplete` ("could not prepare"), and none of its steps run: a check that cannot be given its evidence cannot pass (decision 3).

The sandbox suite declares one preparation, `scripts/checks/app-template-tags.mjs`. It fetches every `app-template/*` tag from origin before pytest runs. Three tests in `sandboxes/tests/test_projects/test_sync_ownership.py` read those tags and skip when `app-template/web/v1.0.0` is absent, and a shallow Development Sandbox clone carries none of them, so the regular check was incomplete unless someone fetched the tags by hand. When origin cannot be reached, the preparation passes only if the release tag is already in the clone; otherwise it reports why and the check is incomplete. The pytest step stays the first step, because affected selection narrows step 0 to the reached test files.

Verification (2026-12-18):

- `node --test scripts/checks/app-template-tags.test.mjs scripts/checks/runner.test.mjs scripts/checks/registry.test.mjs`: 41 passed. The new preparation and registry cases failed before the change.
- A fresh depth-50 clone with no release tags, on the base code: `sandboxes:pytest` INCOMPLETE, 3 tests skipped, 5646 passed, exit 2.
- The same clone with the change: PASS, 5649 passed, 0 skipped, exit 0. The preparation fetched the tags from GitHub in about 1.3 s.
- Two tests in `sandboxes/tests/test_app_scaffolder/test_cli_and_cloud.py` require a GitHub token (`resolve_gh_token`: `GH_TOKEN`, `GITHUB_TOKEN`, the checkout's `.env`, or `gh auth token`). A clone without one fails them on the base code too, so the clone runs above set a placeholder `GH_TOKEN`.
- Complete run `pnpm check --all` in the factory worktree: 13 passed, 0 failed, 0 incomplete, 1 covered, exit 0. `sandboxes:pytest` ran in 86 s with 5649 passed and no skips. The regular tier took 86 s elapsed against its 60 s budget. The on-demand tier ran 8 checks in 392 s elapsed.

## Amendment (2026-12-19): agent-instruction Markdown

Affected selection treated a changed `.agents/skills/<name>/SKILL.md` as an unowned file with no specific test and widened to every check (14 checks, several minutes and Docker) for an instruction-only Markdown change. No check read `.agents/skills`, so the full run gave no evidence about the skill, while `docs:build` also does not read that directory.

1. **Agent instructions belong to the docs subsystem.** `.agents/` is a docs subsystem root. A changed file under `.agents/skills/` selects the new lightweight regular-tier check `docs:agent-skills`, not every check.
2. **The check validates what the skill files actually declare.** `docs:agent-skills` runs `scripts/checks/agent-skills.mjs`, which checks every `.agents/skills/<name>/SKILL.md` for YAML frontmatter with `name` equal to its directory, a non-empty `description`, and a boolean `disable-model-invocation` when present. It also resolves relative Markdown links in skill Markdown to repository paths. Fenced code blocks are examples and third-party files under `references/` are not link-checked.
3. **Conservative widening is unchanged.** Shared configuration still selects every check in full. A changed code file with no reached dependent test still widens to its subsystem. A changed `.agents/` file outside `.agents/skills/` stays within the docs subsystem or the tests that read it instead of selecting every check.

Alternatives:

- **Run only `docs:build` for skill files.** Rejected: the Zensical build reads `docs/` and `mkdocs.yml`, not `.agents/skills/`, so it would pass without checking a skill file.
- **Silently run no check for skill Markdown.** Rejected: it reopens the silent-skip gap this ADR closed. A broken relative link or invalid frontmatter is detectable cheaply.
- **Keep widening every skill change to all checks.** Rejected: it adds several minutes of unrelated Docker, dashboard and App Template work on every skill edit and gives no skill-specific evidence.

Consequences: a skill edit runs `docs:agent-skills` in the regular tier (plus only the test files that reference `.agents/skills`), while changes to the check runner or its registry still need the complete run.

Verification (2026-12-19):

- `node --test scripts/checks/agent-skills.test.mjs scripts/checks/selection.test.mjs scripts/checks/registry.test.mjs`: 38 passed. The selection test checks that `.agents/skills/next-issue/SKILL.md` selects `docs:agent-skills` in full with no widening and no unowned file, while only tests that reference `.agents/skills` narrow alongside it.
- `node --test scripts/checks/*.test.mjs scripts/dev/*.test.mjs`: 113 passed in 5.3 s.
- `python3 -m pytest -q -n 0 sandboxes/tests/test_documentation_contracts.py sandboxes/tests/test_standards.py sandboxes/tests/test_dev_runner.py`: 33 passed in 14.9 s.
- A changed `.agents/skills/next-issue/SKILL.md` selected `docs:agent-skills` in full plus two narrowed test files (`sandboxes:pytest` and `scripts:node-tests`), 3 of 15 checks, with no widened selection and no unowned file.

## Amendment (2026-12-19): root rendered policy documents belong to the docs subsystem

A change to root `testing.md` was treated as an unowned Markdown file with no specific dependent test and widened affected selection to every check (15 checks, about ten minutes for an eight-file change in [issue #652](https://github.com/sFactory0/software-factory/issues/652)). The docs site renders four root policy documents through the `docs/reference/` symlinks: `testing.md`, `CONTRIBUTING.md`, `GLOSSARY.md`, and `SECURITY.md`.

1. **One shared root-doc list.** `SHARED_ROOT_DOCS` in `scripts/checks/registry.mjs` is the single frozen list containing exactly `testing.md`, `CONTRIBUTING.md`, `GLOSSARY.md`, and `SECURITY.md`. Every entry is in `SUBSYSTEM_ROOTS.docs` and `docs:build.paths`. `subsystemOf` matches roots without a trailing slash exactly. `docs:agent-skills` stays scoped to `.agents/skills/`.
2. **Selection behavior.** Editing any shared root doc is owned by the `docs` subsystem: it selects `docs:build` in full (on-demand) plus the tests the reference graph reaches, narrowed to those test files (`sandboxes:pytest` and `scripts:node-tests` when reached). It does not select `docs:agent-skills`, does not widen, is not unowned, and is not a shared-configuration change.
3. **Conservative widening unchanged.** Shared configuration still selects every check in full; a changed code file with no reached dependent test still widens to its subsystem; an unowned file with no specific dependency still widens to every check.

Alternatives:

- **Map `testing.md` only to contract tests.** Rejected: `docs:build` renders the root document, the other three root policy docs had the same ownership gap, and a contract-test-only mapping would not select the docs build or cover the sibling docs without one-off entries.
- **Expand `docs:agent-skills` to root docs.** Rejected: that check validates skill frontmatter and relative Markdown links under `.agents/skills/`, not rendered documentation pages.

Consequences: a root policy-doc edit runs `docs:build` plus only the tests that read that document, instead of every check.

Verification (2026-12-19):

- `node --test scripts/checks/registry.test.mjs scripts/checks/selection.test.mjs`: 41 passed. The tests assert the four-doc list, that each entry exists and appears in both `SUBSYSTEM_ROOTS.docs` and `docs:build.paths`, that `docs:agent-skills` stays scoped to `.agents/skills/`, and that each shared doc is docs-owned, selects `docs:build` in full, selects no other check whole, selects no `docs:agent-skills`, and has no widened, unowned, or shared file.
- On the real registry, each shared root doc selected `docs:build` whole and narrowed tests only: `testing.md` 2 `sandboxes:pytest` files and 2 `scripts:node-tests` files, `CONTRIBUTING.md` 3 and 1, `GLOSSARY.md` 7 and 1, `SECURITY.md` 3 and 1, with no widening.

## Amendment (2026-12-19): regular-tier budget held by moving the slowest sandbox tests on-demand

[Issue #639](https://github.com/sFactory0/software-factory/issues/639) recorded two complete runs whose regular tier took 86 s and 78 s against the 60 s budget, with `sandboxes:pytest` (about 5,650 tests) as the longest regular check. The decision keeps the 60 s budget, keeps the sandbox suite as one regular check, and keeps Credentials Transfer tests in the regular tier ([testing policy](https://github.com/YoungMahesh/software-factory/blob/main/testing.md), "Preserve expensive contracts"). The slowest non-Credentials-Transfer sandbox test files move to one new on-demand section.

1. **New marker and section.** `pyproject.toml` declares `slow_sandbox` under `[tool.pytest.ini_options] markers`; `ONDEMAND_MARKERS` in `scripts/checks/registry.mjs` includes it; the section helper declares `sandboxes:slow-sandbox` with `tier: "ondemand"`, the default `group: ["sandboxes", "app-template"]`, `requires: ["python-venv"]`, `unitTests: {kind: "pytest", marker: "slow_sandbox"}`, and the existing `pytestStep` plus `excluded: FROZEN_TESTS`. The regular expression is `not (native_t3 or docker_daemon or slow_sandbox)`.
2. **Moved set.** Each moved test file carries one module-level `pytestmark = pytest.mark.slow_sandbox` (the existing `sops` skipif in `test_project_bundle.py` is kept in the same single-line marker list). 106 test files / 1,621 tests carry the marker: all of `sandboxes/tests/test_drive_backup/` and `test_state_backup.py`, plus the slowest remaining files measured in backup, app ownership/deployment, host ingress, Agent Feedback, T3 usage, host configuration, quotas, settings transfer, writing model, workspace/snapshot context, and subprocess CLI/sandbox suites. No `test_credentials_transfer` test is marked. The section's `paths` name the production roots and anchors for these modules, including `sandboxes/sandbox/drive_backup/`, `sandboxes/sandbox/age_passphrase.py`, `sandboxes/sandbox/state_cli.py`, `sandboxes/tests/test_drive_backup/`, and `sandboxes/tests/test_state_backup.py`.
3. **Timing method and evidence.** Measured with `pytest --durations` per the testing policy on this 8-logical-CPU VM (6.7 GiB, Python 3.12.3, pytest 9.2.0, pytest-xdist defaults `-n 4 --dist=worksteal`), with `TZ` and `DEFAULT_TIMEZONE` removed, `DOCKER_CONFIG` set to the empty anonymous directory, and the frozen Clean-Room file ignored. Commands:
   - Before: `env -u TZ -u DEFAULT_TIMEZONE DOCKER_CONFIG="$PWD/.cache/checks/docker-anonymous" .venv/bin/python -m pytest -q -rs -m "not (native_t3 or docker_daemon)" --ignore=sandboxes/tests/test_projects/test_clean_room_docker.py --durations=100` (first run) and the same with `--durations=0` (second run, warm OS cache). The first run passed 5,655 tests and 78 subtests in 93.64 s (98 s wall); the warm run passed 5,655 tests and 78 subtests in 84.49 s (86 s wall). Displayed durations (>0.005 s threshold) totalled 286.22 s: 49.17 s setup, 236.56 s call, 0.49 s teardown (12,633 shorter duration records hidden). The slowest individual tests were `test_drive_backup/test_service.py::test_connect_stores_encrypted_connection_and_reveals_recovery_passphrase` (10.72 s call; 11.25 s in the first run), `test_t3_usage/test_store_and_routes.py::test_host_state_and_t3_usage_backups_include_usage_store_plain_and_encrypted` (5.42 s call), `test_drive_backup/test_routes.py::test_uploaded_restore_preview_pauses_writer_uploads_until_confirm_or_cancel` (4.43 s total), and several `test_state_backup.py` and `test_drive_backup/test_crypto.py` age-encryption cases (1.35-2.84 s each). Baseline file totals included Drive backup service 16.27 s, app ownership deploy 9.51 s, state backup 8.84 s, host ingress changes 6.63 s, Agent Feedback validation 6.37 s, T3 usage store 5.86 s, app ownership host overlay 5.49 s, and Drive backup crypto 5.45 s; Credentials Transfer files (17.96 s, 7.57 s, 5.28 s, 3.11 s) stayed regular.
   - After: `env -u TZ -u DEFAULT_TIMEZONE DOCKER_CONFIG="$PWD/.cache/checks/docker-anonymous" .venv/bin/python -m pytest -q -rs -m "not (native_t3 or docker_daemon or slow_sandbox)" --ignore=sandboxes/tests/test_projects/test_clean_room_docker.py --durations=0` passed 4,034 tests and 9 subtests in 40.94 s (43 s wall) with low load (load average 0.75 at start). Displayed durations (>0.005 s) totalled 112.91 s: 22.81 s setup, 90.06 s call, 0.04 s teardown (9,566 shorter duration records hidden). The remaining regular suite is 4,039 collected tests (4,034 run plus the frozen file ignored), down from 5,674 collected.
   - Runner: `pnpm check --all` complete run on the final tree passed with exit 0: 15 passed, 0 failed, 0 incomplete, 1 covered. `sandboxes:pytest` passed in 56 s (4,034 tests and 9 subtests in 51.69 s); `sandboxes:slow-sandbox` passed in 63 s (1,621 tests and 69 subtests in 61.19 s); `sandboxes:native-t3` 60 s, `sandboxes:docker-daemon` 15 s, `docs:build` 6 s, `docs:agent-skills` 2 s, `dashboard:test` 12 s, `dashboard:typecheck` 5 s, `dashboard:build` 6 s, `dashboard-deployer:test` 1 s, `dashboard-deployer:typecheck` 4 s, `dashboard-deployer:build` 7 s, `resource-plane:test` 28 s, `app-template:packages` 82 s, and `app-template:integration` 216 s. The runner printed `Regular tests: 6 checks ran in 56s elapsed, 81s summed over checks (budget 60s).` and `On-demand tests: 9 checks ran in 493s elapsed, 484s summed over checks.` Wall time was 493 s.

Alternatives:

- **Split the sandbox suite into more regular checks.** Rejected: checks share the `sandboxes` and `app-template` resource groups and serialize, so splitting does not reduce elapsed time while adding check startup and duplicated setup; parallelizing risks the contention and flakiness seen in [issue #634](https://github.com/sFactory0/software-factory/issues/634).
- **Raise the 60 s budget.** Rejected: the budget separates quick feedback from slow verification; the operator chose to keep it and move slow tests on-demand.
- **Move Credentials Transfer tests too.** Rejected: the testing policy and [ADR 0132](0132-settings-export-and-credentials-transfer.md) require real encryption, wrong-passphrase, damaged-file, `age` compatibility, and route roundtrips in the default suite whenever affected and in complete runs.
- **Move only Drive backup and state backup.** Rejected by measurement: those removed about 35 s of test time and left the regular tier near or above 60 s; the additional ranked files were required to bring the measured tier under budget.

Consequences: the default regular tier runs 4,039 collected sandbox tests and fits the 60 s budget; the 1,621 moved tests still run in `pnpm check --all`, and affected selection runs the matching on-demand section whenever a moved test or its reachable implementation changes. Marked tests are left out of `pnpm check --regular` but stay in `pnpm check`; complete-run coverage is preserved. `testing.md` now names `slow_sandbox` among the on-demand markers, and `readme.md` lists the slow sandbox section among the on-demand checks.


## Amendment (2026-12-19): system-map/ edits belong to the docs subsystem

Editing `system-map/entry-points.yaml` and `system-map/ui.yaml` widened affected selection to every check (16 checks, including the Docker-backed Resource Plane and App Template suites) because `system-map/` belonged to no subsystem and the map validator's read was declared rather than a scanned specific dependency ([issue #637](https://github.com/sFactory0/software-factory/issues/637)). Zensical does not read that directory.

1. **`system-map/` is a docs subsystem root.** `SUBSYSTEM_ROOTS.docs` includes `system-map/`. `docs:build.paths` and `docs:agent-skills.paths` stay unchanged: Zensical builds `docs/` and `mkdocs.yml` without reading `system-map/`, and `docs:agent-skills` stays scoped to `.agents/skills/`.
2. **Selection narrows to the reached contract and standards tests.** `DECLARED_READS` keeps `sandboxes/tests/test_system_map.py` reading `.`, and the graph and selection rules are unchanged. A changed `system-map/*.yaml` file is docs-owned, reaches `sandboxes/tests/test_system_map.py`, `sandboxes/tests/test_documentation_contracts.py` and `sandboxes/tests/test_standards.py`, and selects only `sandboxes:pytest` narrowed to those files. It does not widen, is not unowned or shared configuration, and selects no full check, `docs:build`, `docs:agent-skills`, dashboard, Resource Plane or App Template check. An unexpected `system-map/*.yaml` path behaves the same.
3. **Conservative widening is unchanged.** Shared configuration still selects every check in full; a changed code file with no reached dependent test still widens to its subsystem; an unowned file with no specific dependency still widens to every check.

Alternatives:

- **Add a dedicated check for System Map YAML.** Rejected: `sandboxes/tests/test_system_map.py` already validates the map and runs in the regular `sandboxes:pytest` suite. A second check would duplicate its coverage and add check-tier and prerequisite maintenance.
- **Map `system-map/` to `docs:build`.** Rejected: the Zensical build reads `docs/` and `mkdocs.yml`, not `system-map/`, so it would add an unrelated on-demand build without verifying the map.
- **Treat declared reads as specific dependencies.** Rejected: `test_system_map.py` reads `.` and `test_standards.py` reads `**/*.py`; treating repository-wide scans as specific would suppress conservative widening for unreferenced code files and hide graph gaps. Giving `system-map/` docs ownership fixes this gap without weakening widening.

Consequences: a system-map edit runs only the narrowed regular sandbox suite (System Map, documentation contract and standards tests), not the full or on-demand checks; changes to the check runner or its registry still need the complete run.

Verification (2026-12-19):

- `node --test scripts/checks/selection.test.mjs scripts/checks/registry.test.mjs`: 43 passed. The new selection case asserts an existing and a new `system-map/*.yaml` path is docs-owned, selects only narrowed `sandboxes:pytest` including `sandboxes/tests/test_system_map.py`, and has no widening, unowned or shared file or full check; the registry case asserts the docs root, existing map files and contract test, regular-only test membership, and that `docs:build` and `docs:agent-skills` paths do not claim `system-map/`.
- `.venv/bin/python -m pytest -q -n 0 sandboxes/tests/test_system_map.py`: 66 passed in 2.48 s.
- Selection for `system-map/entry-points.yaml`, `system-map/ui.yaml` and a new `system-map/new-section.yaml` each reported 1 of 16 checks selected: narrowed `sandboxes:pytest` with `sandboxes/tests/test_documentation_contracts.py`, `sandboxes/tests/test_standards.py` and `sandboxes/tests/test_system_map.py`; no widened, unowned or shared file and no `docs:build`, Resource Plane or App Template check.

## Amendment (2026-12-19): explicit dependencies replace production directory fan-out

Decision 1 above says "Directory literals in production code are ignored", while `scripts/checks/graph.mjs` emitted a trailing-slash directory key for a rooted production path literal. That gap reached an environment-image chain: changing `sandboxes/scripts/setup.sh` matched the `sandboxes/scripts/` key emitted from `sandboxes/shared/image/_paths.py`, reached `sandboxes/shared/image/__init__.py` and fanned out to every `shared.image` consumer (194 regular sandbox test files, about 71 s against the 60 s budget; [issue #632](https://github.com/sFactory0/software-factory/issues/632)). PR #670's complete selection-reason output stays in place.

1. **Production references contribute exact files and modules only.** A production path literal or path variable names an exact repository file or a Python/Node module, never a trailing-slash directory key. Rooted production directory literals and production glob or scan constants do not fan out. Tests and test support files keep directory keys, so their directory sweeps still reach them, and production exact-file literals still link to their consumers.
2. **Explicit dependencies declare the exact paths that imports and literals miss.** `EXPLICIT_DEPENDENCIES` in `scripts/checks/registry.mjs` lists `{test, paths}` entries whose `paths` are exact existing repository files, never directories, prefixes or globs. `scripts/checks/graph.mjs` links them into the scanned graph rather than the declared-read map, so they count as specific dependencies: the named change reaches the test and prevents conservative subsystem widening, and selection's reason chain names that exact path.
3. **Declared reads stay non-specific.** `DECLARED_READS` remains for repository-wide and directory-sweep reads. Exact, whole-repository, directory-prefix and glob declared reads never count as the specific dependent that suppresses widening.
4. **Environment image and startup coverage is explicit.** The declared paths name `sandboxes/scripts/setup.sh`, `sandboxes/shared/startup.sh`, every `sandboxes/shared/startup.d` stage script, `sandboxes/shared/image/manifest.yaml`, `sandboxes/shared/openshell-startup.sh` and `sandboxes/shared/openshell-policy.yaml` for genuine image/startup tests, including `sandboxes/tests/test_sandbox/test_t3_startup.py`, `sandboxes/tests/test_sandbox/test_claude_runtime.py` and `sandboxes/tests/test_openshell/test_image.py`. Unrelated `shared.image` consumers are not declared. Unknown or unreferenced code files still widen to their subsystem, an unowned file with no specific dependency still widens to every check, shared configuration still selects every check, and no reference is skipped silently.
5. **No semantic writer filtering.** Selecting only tests that "exercise a writer" is not authorized. Selection remains the declared reference graph plus explicit exact-path dependencies, with conservative widening as its safety bound.

Alternatives:

- **Keep rooted production directory keys and rely only on complete explanations.** Rejected: PR #670 made the reason list complete, but `setup.sh` still selected 194 regular test files and exceeded the 60 s budget.
- **Treat declared reads as specific dependencies.** Rejected: whole-directory and glob reads would suppress widening for unreferenced code and hide graph gaps.
- **Implement semantic writer-coverage filtering.** Rejected: not authorized, and text scanning cannot decide which test exercises a writer without risking silent skips.
- **Drop startup/image declarations with the fan-out.** Rejected: the named startup and image tests would be silently skipped when those scripts or image inputs change.

Consequences: a `setup.sh` change selects only narrowed sandbox checks for genuine environment image/startup tests, with no `_paths.py` to `shared/image/__init__.py` fan-out; a startup stage or OpenShell startup/policy change selects its genuine tests without subsystem widening; unknown code still widens conservatively. Registry tests require every declared test and exact file path to exist. Changes to `scripts/checks/` remain shared configuration and still need `pnpm check --all`.

Verification (2026-12-19):

- `node --test scripts/checks/*.test.mjs`: 89 passed, including the new synthetic production-directory, explicit-dependency, non-specific declared-read and real-registry selection cases plus `scripts/checks/graph.test.mjs` graph cases; `scripts/checks/registry.test.mjs` verifies every explicit test and exact file path exists.
- `.venv/bin/python -m pytest -q -n 0 sandboxes/tests/test_adr_contracts.py sandboxes/tests/test_documentation_contracts.py sandboxes/tests/test_standards.py`: 35 passed in 2.21 s.
- Selection for `sandboxes/scripts/setup.sh` printed every reason without truncation, selected 35 regular sandbox test files, 11 slow-sandbox test files, 1 docker-daemon test file and 3 narrowed `scripts:node-tests` files, including `test_t3_startup.py`, `test_claude_runtime.py` and `test_openshell/test_image.py`, with no `sandboxes/shared/image/_paths.py` or `shared/image/__init__.py` chain, no unrelated `shared.image` consumers, and no widened, unowned or shared files.
- The six-file PR #604-equivalent change (`docs/adr/0150-launch-options-are-declared-once.md`, `sandboxes/scripts/setup.sh`, `sandboxes/shared/provider_setup.py`, `sandboxes/tests/test_provider_setup.py`, `sandboxes/tests/test_sandbox/test_t3_startup.py`, `sandboxes/tests/test_sandbox/test_usage_access_writers.py`) selected 5 of 16 checks with 39 narrowed `sandboxes:pytest` files, 1 `sandboxes:docker-daemon`, 11 `sandboxes:slow-sandbox`, 1 `scripts:node-tests`, and full `docs:build`, printing all reasons with no widened, unowned or shared files.
- Complete `pnpm check --all`: passed, 15 passed, 0 failed, 0 incomplete, 1 covered (`scripts:node-tests` covered by `sandboxes:pytest`). On-demand tests: 9 checks ran in 651s elapsed, 665s summed over checks.

## Amendment (2026-12-20): Docker Cloud `medium`, bounded check timeouts and serial native T3 checks

Issue #622 recorded that complete checks in a Docker Cloud `small` sandbox (2 CPU / 4 GiB, uid 1000) were unreliable: `sandboxes:native-t3` stalled under pytest's default parallel workers while a serial `-n 0` run passed, `dashboard-deployer:build` was OOM-killed during `next build` with exit 137, and some tests hit `PermissionError` on unreadable `/root` paths. Unreadable `/root` probes now count as absent (PR #674), and PR #675 added the runner contract below. The operator chose `medium` (4 CPU / 8 GiB) as both the supported size for complete checks and Next.js builds and the built-in Docker Cloud launch default.

1. **Supported and default Docker Cloud size.** A complete `pnpm check` and Next.js dashboard builds are supported on Docker Cloud `medium` (4 CPU / 8192 MiB). `medium` is the built-in default for the Host Defaults key `docker_cloud_size` and an unchanged launch (`DEFAULT_DOCKER_CLOUD_SIZE` in `sandbox/docker_cloud_sizes.py`); Fresh Launch still sends no `docker_size` when the operator keeps the Host Default, and a saved Host Default overrides the built-in default. All five named pairs remain selectable with `--docker-size` or Host Defaults. `small` (2 CPU / 4 GiB) remains selectable but can OOM-kill Next.js builds with exit 137.
2. **Every check step and preparation is bounded and owns its process group.** Each declared step and preparation runs in its own process group. The runner defaults to 300 s per step and 120 s per preparation, overridable with `--step-timeout` and `--prepare-timeout` in whole seconds. A step that exceeds its timeout is killed with its whole group and fails its check as a normal failed check naming the timed-out command and exit status 124; a preparation that exceeds its timeout is killed with its whole group, makes its check incomplete, and names the command and exit status 124. SIGINT or SIGTERM cancels active groups, fails pending checks, and reports a normal failed verdict with exit status 1. Native T3 fixtures and `t3_usage_harness.py` clean up descendants so no `/opt/t3/t3 serve` or `__process-launcher` descendant escapes.
3. **Native T3 checks run serially.** The `sandboxes:native-t3` section runs pytest with `-n 0` because its real T3 Code servers contend under parallel xdist workers; the other checks keep their worker defaults, and `pytest -n 0` remains the serial debugging run.
