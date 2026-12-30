# Testing policy

Read and follow this policy when creating, changing, reviewing, or removing tests, changing test configuration, or choosing verification for a change. It applies across the repository; subsystem instructions and package scripts supply the commands for each subsystem.

The goal is useful confidence in observable behavior with a short, reliable feedback loop. Test counts and coverage percentages alone do not establish that confidence.

## Decide what needs coverage

1. Identify the behavior or contract at risk and the concrete mistake a test would catch. Search for existing coverage before adding another case.
2. For new behavior, add the smallest set of cases that distinguishes correct behavior from plausible defects. Include applicable boundaries and failures: invalid input, authorization, partial failure, rollback, retries, or concurrency. Each case must exercise a distinct risk.
3. For a bug, reproduce the actual failure with a regression test before fixing it when a suitable seam exists. Confirm that the test fails for the original defect and passes after the fix. If a faithful automated reproduction is unavailable, record the limitation and the verification used.
4. For a refactor, establish the existing behavior first. Preserve that behavior unless the change explicitly calls for a new contract. Structural test decomposition preserves every case and assertion, as required by [ADR 0027](https://github.com/YoungMahesh/software-factory/blob/main/docs/adr/0027-universal-file-line-budget-and-test-suite-decomposition.md).
5. For a reversible, low-impact change already covered by existing checks, use those checks and explain why no new test is needed. Documentation edits, mechanical changes, and trivial presentation adjustments do not automatically justify new test code.

Done when each proposed case names a defect it would detect, and each material behavior change has appropriate coverage or an explicit verification limitation.

## Choose the seam and method

Exercise the module through the interface its callers use. A private dependency seam may substitute an expensive collaborator while keeping the real behavior under test. Prefer these methods:

| What is being checked | Method |
| --- | --- |
| Rules, parsing, validation, or transformations | Real inputs and outputs; parameterize distinct equivalence classes and boundary values. |
| Filesystem or SQLite behavior | Real temporary files or databases, including transactions, permissions, and failure cleanup where relevant. |
| Third-party or cloud interaction | Inject a scripted adapter or mock at the external seam; verify requests and handling of realistic responses and failures. |
| Shared behavior across adapters or providers | Test the shared contract once, parameterized over relevant adapters; separately check adapter-specific translation. |
| HTTP or command-line behavior | Exercise the real route or command with isolated state and controlled dependencies; assert status, output, and resulting state. |
| Docker, native tools, or package installation | Keep representative real integration checks for the external contract; use adapters for the broader orchestration matrix. |
| UI behavior | Exercise user actions and visible results with the subsystem's existing tools; cover relevant loading, error, and accessibility behavior. |

The Sign-in store is an existing example of shared behavior tested once for every Provider: its Sign-in Lease rules are exercised against the store, and each Provider supplies only its login flow ([ADR 0214](https://github.com/YoungMahesh/software-factory/blob/main/docs/adr/0214-sign-ins-are-held-on-the-factory-host-and-leased.md)). If testing a rule requires extensive patches to private functions or unrelated setup, consider a smaller module interface or an internal dependency seam before adding another layer of mocks.

## Make assertions prove behavior

- Name tests for the condition and expected result. Keep setup, action, and assertions easy to distinguish; fixtures should make relevant inputs visible.
- Derive expected results independently of the implementation. A test that invokes the same calculation to produce both actual and expected values cannot detect a defect in that calculation.
- A fake supplies collaborator responses; the production module must still perform the behavior being asserted. For example, idempotency needs repeated execution of the real operation and evidence that the second execution changes nothing. A mock that computes its own idempotency is insufficient.
- Assert meaningful outputs, state changes, side effects, and failure invariants. Call counts matter when they express a contract such as one dispatch, no duplicate charge, or no external action after validation fails.
- Use source-text or snapshot assertions for deliberate artifact contracts, such as generated configuration, persisted identifiers, or wire formats. Prefer behavioral checks for execution semantics. Avoid pinning incidental formatting or private function names.
- Pin a shared default once in a characterization test; other layers derive their expectation from the source or a synthetic fixture. A duplicated oracle causes change amplification.
- Registry agreement tests are useful where independent copies cannot be derived. Generating both sides from the same registry only tests agreement with itself; see [ADR 0148](https://github.com/YoungMahesh/software-factory/blob/main/docs/adr/0148-factory-facts-are-declared-once-in-tables.md).

## Keep tests isolated and parallel-safe

- Unit tests use synthetic credentials and controlled dependencies, with no paid cloud calls or live external services. Preserve existing HTTP and state-isolation guards; mock Modal cloud calls at the adapter seam.
- Give each test isolated mutable state. Use temporary paths, unique resource names, and test-specific database locations. Restore environment variables, working directories, module-level state, and caches during teardown.
- Pass a controlled environment to subprocesses. Model relevant inherited variables explicitly so operator settings cannot silently change a test's result. In particular, isolate ambient `GH_ORG`/`GH_ORG_NAME` values and supply a launch test's organization through a temporary `.env` or a resolved test double.
- Allocate local ports dynamically and coordinate startup with bounded readiness checks. Use events or barriers for concurrency; use controllable clocks for timer rules. Real timeout tests should use the shortest interval that still checks the real timeout path reliably.
- Clean up processes, containers, networks, volumes, and temporary credentials in `finally` blocks or fixture teardown, including on failure. Shared fixture scope is appropriate for immutable setup; mutable state must remain independent.
- Collection and parameter ordering must be deterministic across workers. Tests must pass alone and in the complete parallel suite without depending on execution order.
- Test module names must be unique under pytest's default `prepend` import mode: two files with one name fail collection with an import file mismatch. A module is named by its dotted path from the top-most package it sits in (a directory with `__init__.py`), or by its file stem when its own directory is not a package. Inside packages the package path keeps names distinct, so a repeated stem such as `test_store.py` is fine there; in a directory without `__init__.py`, choose a stem that no other module under `sandboxes/tests` uses, named for the behavior under test. Adding or removing an `__init__.py` renames the modules it affects, so rerun the check after it. `sandboxes/tests/test_standards.py` checks every module except `conftest.py` files; pytest clears and reloads each of those under the bare name `conftest`.

Integration tests may require local Docker, installed binaries, or network access to fetch public dependencies. State those requirements and use each suite's established skip or required-tool mechanism. A skipped check is missing evidence, not a pass. Live sandbox verification is separate from ordinary unit testing: follow `AGENTS.md`, use the testing scope, and terminate created sandboxes immediately afterward.

## Preserve expensive contracts while keeping feedback fast

Test an expensive dependency at its own seam and use a fast adapter for tests concerned with consuming rules. Keep the real adapter covered, including its production default wiring, serialization, and representative end-to-end behavior. A test double verifies the consumer's behavior under its scripted responses; it cannot establish the external dependency's correctness.

For `age_passphrase` and encrypted `modal-sandbox state backup`/`restore`, keep real encryption, wrong-passphrase, damaged-file, plaintext-leakage, and `age` compatibility tests in the default suite. `test_age_passphrase.py` stays in the regular tier, and the encrypted state backup tests run in the on-demand `slow_sandbox` section. Both follow affected selection: they run whenever their implementation, dependencies or contracts are affected, and always in a complete (`pnpm check --all`) run. Guards that check repository sources, the agreement of copies, and the two sign-in route guards that assert no response carries a token or auth file (`test_claude_routes.py`, `test_codex_routes.py`) stay in the regular tier; `REGULAR_GUARDS` in [`scripts/checks/registry.mjs`](https://github.com/YoungMahesh/software-factory/blob/main/scripts/checks/registry.mjs) names them ([ADR 0187](https://github.com/YoungMahesh/software-factory/blob/main/docs/adr/0187-developer-checks-and-prepared-test-run-builds.md), amended 2026-12-28). Other credential-boundary tests run in the on-demand `slow_sandbox` section under affected selection and in `pnpm check --all` (ADR 0187 rule 3). Production encryption strength and safety checks must never be reduced to speed up tests; the retained contract is recorded in [ADR 0132](https://github.com/YoungMahesh/software-factory/blob/main/docs/adr/0132-settings-export-and-credentials-transfer.md) decision 7 and [ADR 0245](https://github.com/YoungMahesh/software-factory/blob/main/docs/adr/0245-retire-credentials-transfer.md).

Measure before optimizing. Use per-test timings to distinguish execution, fixture setup, and teardown costs. Compare the same scope, tooling, and resource limits, and report cache or environment differences. Reduce repeated expensive work before deleting useful fast cases. Timing measurements inform changes; avoid fragile wall-clock assertions unless timing is itself the contract.

## Maintain and prune the suite

- Extend an existing relevant case or parameter matrix when it clearly expresses the new risk. Keep separate cases when their behavior or failure diagnosis differs.
- Remove or replace a case only with a concrete reason: a tautology, unreachable assertion, duplicated contract, mock-only behavior, or a retired feature. Identify the surviving coverage or the intentionally removed contract. A slow test is not automatically low value.
- Treat behavior-preserving decomposition separately from pruning. Follow the file budgets and decomposition rules in `AGENTS.md`; moving tests between files must preserve discovery, cases, and assertions.
- Diagnose flaky tests as defects in the test or implementation. Fix isolation, synchronization, or the underlying behavior rather than hiding failures with reruns, larger sleeps, broad skips, or weaker assertions. Any necessary temporary skip or expected failure needs a specific reason and a tracked follow-up.

## Verify and report

1. During development, run the smallest relevant group. For Python, `pytest -n 0 sandboxes/tests/test_standards.py` illustrates a focused serial run. For other subsystems, use their existing package scripts.
2. Before finalizing, run `pnpm check` ([ADR 0187](https://github.com/YoungMahesh/software-factory/blob/main/docs/adr/0187-developer-checks-and-prepared-test-run-builds.md), amended 2026-12-19). It compares the branch and working tree, including staged, unstaged and untracked files, against the merge base with `origin/main` (`--base REF` overrides it); follows imports, path literals, conftest fixtures and declared reads to the tests and checks they affect; and prints why each check was selected. Python and `scripts/` Node checks narrow to the reached test files. Project tests, typechecks, builds, Resource Plane and App Template checks run whole when their paths change. A changed code file with no reached dependent test widens to its subsystem; an unknown unowned file with no specific dependency or shared configuration widens to every check, while declared static `NO_CHECK_PATHS` are reported unowned and select no checks and static files read by a test link to that test through `EXPLICIT_DEPENDENCIES` instead of widening. Check-runner tests live in `scripts/check-tests/` outside shared configuration, so editing one narrows affected tests instead of selecting every check; editing production runner code under `scripts/checks/` or shared configuration still selects every check. Agent-skill Markdown under `.agents/skills/` runs the lightweight `docs:agent-skills` check (plus the tests that read it), not every check. Root rendered policy documents (`testing.md`, `CONTRIBUTING.md`, `GLOSSARY.md`, `SECURITY.md`) belong to the `docs` subsystem: editing one selects `docs:build` in full plus the tests that read it, not every check. Files under `system-map/` also belong to the `docs` subsystem: editing one selects the reached System Map and documentation contract tests narrowed to those files, not every check or `docs:build`. `pnpm check --all` is the complete run; use it for broad or uncertain changes or when changing the check runner itself. `pnpm check --regular` and `pnpm check --on-demand` restrict affected selection to a tier, and naming a subsystem or check runs it in full. A check reports `covered` only when another selected check confirms in this run that it executes its covering tests. Reuse a passing verification result when a later follow-up changes only docs or screenshots and invalidates no code; run the affected docs check when a docs-only follow-up needs verification. Root `pytest` covers the sandbox Python suite, not the JavaScript subsystems. Its worker defaults are configured in `pyproject.toml`; `-n 0` supports debugging and `-n 2` overrides the worker count. A test marked `native_t3` or `slow_sandbox` belongs to an on-demand section and is left out of the regular run.
3. Report commands, pass/fail and skip counts, and any unavailable integration or live verification. Explain additions, removals, and changed test-double coverage. For performance changes, report comparable before/after timings and any change in which cases ran. Name each on-demand check that ran with its result and time, copy the run's `On-demand tests:` line, or write `On-demand tests: none (0s).` Name any required on-demand check that did not run and why. If selection widened to a subsystem or the whole repository, report the reason. Include the PR evidence required by `AGENTS.md`.

Done when required checks pass, failures are resolved, skipped or unavailable checks are disclosed, cleanup is complete, and the change's claimed behavior is supported by the evidence.

### Command references

Keep subsystem command details with their owners rather than copying them here:

- [Root setup and verification](https://github.com/YoungMahesh/software-factory/blob/main/readme.md#verification-and-documentation) and [contribution workflow](https://github.com/YoungMahesh/software-factory/blob/main/CONTRIBUTING.md).
- [Factory Dashboard](https://github.com/YoungMahesh/software-factory/blob/main/dashboard/README.md).
- [Resource Plane](https://github.com/YoungMahesh/software-factory/blob/main/resource-plane/README.md).
- [App Template starter modules and integration checks](https://github.com/YoungMahesh/software-factory/blob/main/app-template/README.md#developing-and-testing-the-template); this blueprint is outside the root pnpm workspace.
