---
name: adopt-project
description: Adopt an existing repository into Software Factory when the operator asks to adopt Factory Features; guide detection, comparison with the factory's own implementations, explicit approval, integration on a branch, and post-merge verification.
---

# Adopt a Factory Project

**Instruction contract: 1.** Run `modal-sandbox projects status <repo>` before starting. If it reports incompatible instructions, use the refresh action it prints; if it reports a fact as unknown, do not guess it.

Use this skill when the operator wants to adopt an existing repository. It is the guided, in-sandbox equivalent of the Factory Dashboard's **Projects** page, with the same:

- seven steps;
- Project API;
- exact-text confirmation;
- Project Store.

## Choose the mode first

- **Integration-only mode.** The launching prompt says `Mode: integration-only` or `Dashboard prerequisites complete (confirmed adoption sha256 ...)`, or the prompt already contains the confirmed feature list.
  - Skip steps 1–5 and start at step 6, except the Compare exception below.
  - **Compare exception.** Step 3 runs only when this is the project's first Project Adoption of these features and `modal-sandbox projects compare show <repo>` reports none stored (it exits 1 when none is saved). Then follow step 3. The comparison never blocks integration and cannot change the confirmed feature list.
  - Do not re-run `connect`, `detect`, `provision`, or `verify` in this sandbox.
- **Guided mode.** Any other invocation.
  - Ask the operator for the inputs below and execute the steps in order.
  - Ask with [`detailed-questions`](../detailed-questions/SKILL.md), which owns the question channel and format.
  - Never infer confirmation from the adoption request or from silence.

```mermaid
flowchart TD
  M{"Which mode?"}
  M -->|"integration-only"| IX{"First adoption and no comparison stored?"}
  IX -->|"yes"| IC["3 Compare (never blocks)"] --> I["6 Integrate"]
  IX -->|"no"| I
  M -->|"guided"| C["1 Connect"] --> D["2 Detect"] --> CM["3 Compare (when it applies)"] --> CF{"4 Confirm exact text and sha256"}
  CF -->|"cancel"| X["Stop: nothing provisioned"]
  CF -->|"confirm"| P["5 Provision"]
  P -->|"sha256 refused: show new text"| CF
  P --> I
  I --> PR["Pull request: operator reviews and merges"]
  PR --> V["7 Verify, or hand off the command"]
```

The seven steps are the same as the table at the bottom of the Factory Dashboard's Projects page:

1. **Connect** — register the repository. No code changes.
2. **Detect** — read the default branch and report evidenced services. No writes.
3. **Compare** — privately compare the project's own implementation with the factory's.
4. **Confirm** — choose features and sign-up mode, then confirm the exact text and sha256.
5. **Provision** — create the Resource Plane resources and record Staging Credentials.
6. **Integrate** — install packages, sync payload, write glue, run checks, open a pull request.
7. **Verify** — after merge, deploy and check health, then record the verified features.

- The Project API owns validation, dependencies, exact text, the SHA-256 confirmation, and provisioning.
- The skill only collects the operator's input, displays what the API returns, and performs the code integration.

## 1. Connect

1. Ask for the repository if the operator has not named one. When the current checkout has an `origin`, propose its bare repository name first; otherwise ask for a bare name in `GH_ORG_NAME`.
2. Run `modal-sandbox projects connect <repo>`.

- This registers the repository in the Factory Host Project Store. It does not modify the repository.
- If the command reports a pending registration receipt, give the operator the printed `modal-sandbox projects retry <receipt>` command.

## 2. Detect

```bash
modal-sandbox projects detect <repo> --json
```

- Show the detected services (feature, libraries, files), adopted features, stale/behind entries, and any unrecognized libraries.
- Treat an unrecognized library as a question for the operator.
- Detection writes nothing.

## 3. Compare

Run this at a project's first Project Adoption of each feature and whenever the operator asks, never on a re-run of `detect`.

1. Run `modal-sandbox projects compare areas` for the checklist.
2. For each area that has a counterpart in the project, compare the project's own implementation with the factory's and record a verdict and a short reason. **Leave the project's product logic out** of the comparison.
   - A package area's source is `app-template/packages/<area>` in the factory repository.
   - The other areas are the matching starter files under `app-template/`.
3. Derive at most five proposals, each from an area where the project is better or equal, with:
   - a named criterion;
   - evidence that is a generic scenario or test;
   - a statement of why every project gains.
4. Write the report in the [report format](comparison-report.md), outside the project checkout. Run `modal-sandbox projects compare save <repo> <report-file>`, then `modal-sandbox projects compare check <repo> <proposal-id>`.
5. Fix every problem `save` lists and save again. A refusal means edit that proposal in the report, save, and check again.
6. Show the operator the verdicts and, for each passed proposal, the exact text `check` printed.

Rules:

- An Implementation Comparison **never blocks Project Adoption**: continue whatever the verdicts, and tell the operator that **declining a feature keeps the project's own implementation** of that service.
- Practices are re-implemented in the factory's own code and words and **never copied**.
- **The report is private** (the Project Store). A proposal becomes a public issue, so write it with invented example names and no project name, code, comment or secret.
- **A declined proposal is remembered** and never proposed again.
- The operator may run `modal-sandbox projects compare decide <repo> <proposal-id> declined` or `modal-sandbox projects compare file <repo> <proposal-id>` from the dashboard or the CLI.
- In a Development Sandbox, the guided skill may call the same Project API after showing the exact text and receiving an explicit **`--confirm <sha256>`** approval.
- File still runs the leak guard and never files twice.

## 4. Confirm

1. Present the detected and operator-selected features, their dependencies, and the resources each would create.
   - `database`, `auth`, and `object-storage` can be detected.
   - `styling`, `mobile`, and `agent-skills` require operator choice.
   - Do not infer approval from the adoption request.
2. Ask the operator which features to adopt. Seed the list with the detected, unadopted services; include required dependencies automatically and say which feature pulled each one in.
   - If `auth` is selected, sign-up is **open to any email** by default (ADR 0178). Offer **closed to an allowlist** and ask for addresses only if that mode is chosen.
   - If no `auth` is selected, say the Staging Environment will be publicly reachable and get explicit agreement.
3. Show the exact adoption text and sha256 with:

```bash
modal-sandbox projects preview <repo> --feature <feature> --json
modal-sandbox projects preview <repo> --feature auth --signup-email <email> --no-signup-open
```

4. Read the printed text to the operator. Then ask for one explicit choice:
   - **Confirm and continue** — provision in the next step with the printed `--confirm <sha256>` and the same feature and sign-up options.
   - **Cancel** — do not provision.

- The sha256 must match the text the operator reviewed. If `preview` now prints a different sha256, show the new text and ask again.
- Never provision features the operator has not confirmed against the exact text.

## 5. Provision

Only after confirmation, run:

```bash
modal-sandbox projects provision <repo> <feature>... --confirm <sha256>
```

- The Factory Host recomputes the exact adoption text and refuses a `--confirm` sha256 that no longer matches. If it refuses, show the new text from `projects preview` and ask again.
- Report the created or already-existing resources and which `staging.env` keys changed, never a value.
- Provisioning creates empty resources and moves no data. The operator plans and performs data movement outside the sandbox, using explicitly pulled credentials only when needed.
- Staging Credentials remain encrypted in the Factory Host Project Store and never enter the sandbox; never ask for them or pull them for the agent. Local services use local values.

## 6. Integrate

- In guided mode, use the current checkout.
- In integration-only mode, the dashboard has already prepared the sandbox and the confirmed features; do not re-ask for confirmation and do not run `connect` or `provision`.

Before changing the project, read [integration details](integration.md). Before editing glue, read the [glue references](glue-references.md) for every selected feature.

1. Create a project branch.
2. Add only approved Factory Features and their required dependencies, as GitHub Release tarball URLs resolved from `app-template/features.json`.
   - Do not guess a URL.
   - Do not add registry auth, tokens, or `.npmrc` entries.
3. Before the first `sync`, move project-owned services out of `docker-compose.yml`, because `sync` replaces that file with the factory payload.
4. Install and commit the updated lockfile. Then run `modal-sandbox projects sync <repo> --dir <project-path>` to copy the package payload files.
   - If `sync` stops and lists existing files, move the project's own content, commit it, and run `sync` again.
   - Never add `--overwrite <path>` on your own: it replaces that file with the factory's version, so use it only when the operator has agreed that the file's content is to be discarded or has been moved.
5. Adapt the project layout and root scripts to the payload contract instead of editing payload files.
6. Write project-owned glue. Replace the project's own implementation for each approved service while retaining product and domain logic.
   - If the project has a local database, have the operator dump and restore its data when aligning its major version with the Resource Plane (PostgreSQL 16).
7. Add or update the `Factory Project` section of the project's `AGENTS.md`.
8. Run the project's own tests, typecheck, and production build.
9. Review the diff for:
   - retained domain logic;
   - only approved features;
   - expected package URLs and lockfile integrity;
   - synced payload files;
   - absence of credentials or project feature metadata.
10. Open a pull request and report its URL to the operator. Stop for the operator to review and merge it.

## 7. Verify

After the operator merges, give them the exact command with the repository and selected packaged feature names substituted:

```bash
modal-sandbox projects verify <repo> <feature...>
```

Omit the feature list to check every installed package and every recorded package-less feature (`mobile`, `agent-skills`) whose presence markers exist.

Before deployment:

- Without auth, the Staging Environment is fully public: explain that and get explicit agreement.
- With auth, staging sign-up is open by default (ADR 0178). Confirm whether the operator wants it open, or closed with `--no-signup-open` and an allowlist.

What verification does:

- Runs install, typecheck and production build, checks payload files, deploys, and reads Staging Credentials itself. When the project is linked to Vercel hosting, it does not deploy: deployment is requested from the Factory Dashboard.
- Does not run project tests.
- Shows the Clean-Room Run, frozen by ADR 0144, as skipped.
- No longer requires Docker.

Where it runs and what it records:

- `verify` may run on the Factory Host or in a factory-repository Development Sandbox through the Factory Host; project sandboxes are refused.
- In integration-only mode the dashboard has already recorded the prerequisites, so hand off verification rather than running it.
- If data transfer requires credentials, the operator explicitly pulls them outside the sandbox with `pull-repo-env -r <repo> --name staging.env --dest <operator-controlled-path>`.
- Only successful verification of the merged default branch records feature versions and `verified_commit`; nothing is recorded from the branch or before verification.

`mobile` and `agent-skills` have no package:

- `projects verify` checks their registry presence markers (`apps/mobile/app.json` and `apps/mobile/package.json`; `skills-lock.json` and `.agents/skills`).
- It records the version already in the manifest, or the registry version for a first verification.
- Include them in the verify command when they were adopted; do not claim them as completed before verification.
- Preserve any existing manifest entries.

## Boundaries

- Filesystem Snapshot restores keep the skills baked into the older snapshot. This skill applies only when it is present in the running sandbox.
- A Standard Sandbox cannot run Docker. Run a Docker-backed Local Environment in a VM Sandbox.
- The Staging Environment may contain real data. The operator owns data movement and explicit staging credential pulls; keep both outside the sandbox.
- Project records and project environments live in the Factory Host's Project Store (`factory.db`). The project repository contains application code and factory-owned payload, not a connection marker or feature manifest.
