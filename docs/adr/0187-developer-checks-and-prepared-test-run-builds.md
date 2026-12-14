# Developer Checks Run Through One Declared Entry Point, and Test Runs Reuse Prepared Dashboard Builds

**Status**: Accepted; implementation present. Builds on [ADR 0183](0183-test-runs-execute-on-a-dedicated-testing-worker.md) (Test Run isolation, reports, cancellation and the single active run stay as decided), [ADR 0131](0131-local-factory.md) (the dev runner's Node tests keep their place) and [ADR 0179](0179-github-workflows-run-only-by-manual-dispatch.md) (the App Template check mirrors the manually dispatched workflow's commands without running the workflow).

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
