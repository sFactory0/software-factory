# Check-Runner Tests Live Outside Shared Paths and Declared Static Paths Select No Checks

**Status**: Accepted (operator confirmation through Align Design, Q1–Q2 answered yes, 2026-12-30); implemented in the check runner, its test layout, documentation and contract tests. Amends [ADR 0187](0187-developer-checks-and-prepared-test-run-builds.md).

## Context

Affected selection treated too many repository files as if `pnpm check --all` had been requested. The shared path `scripts/checks/` covered both the check runner and its tests, so editing any runner test selected all 16 checks in full. A tracked-file audit on the merged state found:

- 24 files matched `SHARED_PATHS`: 4 root configuration files (`package.json`, `pnpm-lock.yaml`, `pnpm-workspace.yaml`, `pyproject.toml`), `scripts/check.mjs`, and 19 files under `scripts/checks/` (11 runner production files and 8 `*.test.mjs` files).
- 46 additional unowned tracked files (37 PR-asset screenshots, `.github` issue/PR templates, `VISION.md`, `installer/.gitignore`, `installer/README.md`, `landing/favicon.svg`, `landing/styles.css`, `.claude/skills`) widened to every check through the ownership-gap rule because no subsystem owned them and no scanned dependency linked them to a specific test.
- Of those 46, 42 were static paths no test reads; the other 4 are guarded by existing tests through dynamic reads or link resolution that the reference graph cannot see: `landing/favicon.svg` and `landing/styles.css` are read by `scripts/landing/landing.test.mjs`, and `VISION.md` and `installer/README.md` are link targets checked by `sandboxes/tests/test_documentation_contracts.py`. `landing/index.html` is also read by that landing test. `.github/ISSUE_TEMPLATE/absorption-proposal.md` is also asserted retired by that documentation contract, so listing the template directory as a no-check prefix would hide a reintroduced retired file.
- The remaining 16 shared files are genuine shared configuration or production runner inputs and should keep selecting every check.

The 54 accidental triggers made documentation and skill changes that touched one runner test pay for every regular and on-demand check.

## Decision

1. **Check-runner tests live in `scripts/check-tests/`.** The 8 `scripts/checks/*.test.mjs` files move to `scripts/check-tests/*.test.mjs`, with relative imports updated to `../checks/...`. `scripts/checks/` remains in `SHARED_PATHS`, so editing production runner code or a new runner module still selects every check. Existing test discovery for `scripts/<directory>/*.test.mjs` in the check runner and `sandboxes/tests/test_dev_runner.py` discovers the new directory without a new framework. Editing a check-runner test selects affected tests, including narrowed `scripts:node-tests`, and no check runs whole.
2. **Unread static paths select no checks; guarded static paths select only their tests.** `NO_CHECK_PATHS` in `scripts/checks/registry.mjs` explicitly names the 42 static repository paths outside every subsystem that no test reads: `.claude/skills`, `.github/ISSUE_TEMPLATE/bug_report.md`, `.github/ISSUE_TEMPLATE/feature_request.md`, `.github/PULL_REQUEST_TEMPLATE.md`, `.github/pr-assets/`, and `installer/.gitignore`. A changed declared path is still reported as unowned/not covered, selects no check, and never widens. The static files that tests read or link are `EXPLICIT_DEPENDENCIES` instead: `landing/index.html`, `landing/styles.css` and `landing/favicon.svg` link to `scripts/landing/landing.test.mjs`; `VISION.md` and `installer/README.md` link to `sandboxes/tests/test_documentation_contracts.py`. Those files select only their reached tests and never widen. Unknown unowned files, including a new `.github/ISSUE_TEMPLATE/` file, still widen to every check, preserving the conservative fallback for code, configuration and guarded paths.
3. **Regression tests enforce the boundary.** Runner and selection tests assert that no `*.test.mjs` matches `SHARED_PATHS`, no check-runner test lives under `scripts/checks/`, no check runs whole for a check-runner test change, production runner files still select every check, declared no-check paths select nothing and report unowned, no declared no-check path has a specific test dependency, guarded static paths select only their tests without widening, a new issue template still widens every check, an unclassified unowned code file still widens to every check, and `NO_CHECK_PATHS` entries are disjoint, non-stale, unowned, and non-shared.
4. **Documentation and citations follow.** ADR 0187 records this amendment, the ADR index and `mkdocs.yml` include this record, `testing.md` describes the rule, and System Map entries carry the amended-by citation. No runtime state, dashboard surface, scheduler, workflow or repository service changes.

```mermaid
flowchart TD
    F["Changed file"] --> S{"In SHARED_PATHS?"}
    S -->|Yes, production configuration or runner| ALL["Every check runs in full"]
    S -->|No| N{"In NO_CHECK_PATHS?"}
    N -->|Yes| NONE["Reported unowned; no checks selected"]
    N -->|No| U{"Owned by a subsystem or reached by a test?"}
    U -->|Yes| AFF["Affected checks or narrowed tests"]
    U -->|"No: unknown unowned file"| ALL
    F -.->|"Check-runner test under scripts/check-tests/"| AFF
    classDef proposed stroke-dasharray: 5 5
    class S,N,NONE,AFF proposed
```

Legend: solid nodes and arrows show retained behavior; dotted nodes and arrows show the changed classification paths.

## Routine choices

Recorded under [ADR 0236](0236-routine-engineering-decisions-belong-to-agents.md):

- `scripts/check-tests/` is the sibling directory name; `scripts/checks/` remains wholly shared, so no production runner module can be omitted from the shared list.
- `NO_CHECK_PATHS` matching uses directory prefixes for directory entries and exact equality for file entries; `isNoCheckPath` is applied before reference-graph scanning so a declared static path selects no tests even when repository-wide scans mention it.
- A declared static change remains listed in the selection report under `not owned by any subsystem`, preserving visibility without running checks.
- The current 46 offending tracked files are covered: 42 by `NO_CHECK_PATHS` entries and 4 by `EXPLICIT_DEPENDENCIES` to their guarding tests, with `landing/index.html` also linked to the landing test; new static paths are added with a matching tracked file and a regression test, and no-check entries are chosen only when no test reads the path.
- `.github/ISSUE_TEMPLATE/` is listed as its two existing files, not a directory prefix, so a reintroduced retired template remains an unknown unowned file that widens to every check and triggers the documentation contract's absence assertion.

## Consequences

- Editing a check-runner test no longer runs every check; only production runner/configuration changes and the 16 genuine shared inputs do.
- The 54 accidental full-run triggers are classified explicitly; unknown unowned code/config files still select every check until classified or tested.
- Check-runner tests keep running in `scripts:node-tests` and through `sandboxes/tests/test_dev_runner.py`.
- No product runtime behavior, deployment or UI changes.
