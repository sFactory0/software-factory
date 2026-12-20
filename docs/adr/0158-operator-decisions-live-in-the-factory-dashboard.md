# Operator Decisions Live in the Factory Dashboard

**Status**: **Superseded by [ADR 0226](0226-retire-decisions-from-the-core-factory-stack.md)**. Accepted; implemented. Decision 1 is amended on 2026-12-09 (see the Amendment at the end): Decision records live in the Factory State Store. **Also amended by**: [ADR 0180](0180-factory-project-records-live-in-the-host-project-store.md) — the guided `connect-project` skill is the second operator surface. Applies principle 11 of `VISION.md` and extends [ADR 0142](0142-the-factory-absorbs-better-practices-from-the-projects-it-connects.md), [ADR 0143](0143-the-factory-hosts-ssh-key-is-pinned-once-in-the-central-config-store.md) and [ADR 0138](0138-connecting-an-existing-repository-to-the-factory.md).

## Context

The operator still makes several decisions in a terminal or in chat: filing or declining an Absorption Proposal, pinning the Factory Host's SSH key, confirming which Factory Features a project adopts, refreshing a credential, accepting a known verification risk, and approving a deploy. Principle 11 says those decisions belong in the Factory Dashboard. Agents also need a durable record they can consume after the browser closes.

## Decisions

1. **A Pending Decision is one record in the Central Config Store.** It lives at `decisions/<id>.yml` with the kind, subject, exact text, its sha256 where a tool needs one, who may answer, state (`pending`, `approved`, `declined`), timestamps, the answer and evidence links. It never holds a credential value.
2. **The operator answers in the dashboard.** A Decisions inbox shows every pending decision, and the project page shows the ones for that project. The exact text is shown before the answer; an Absorption Proposal also shows the leak-check result.
3. **The CLI consumes the record.** Existing `--confirm` flags remain for scripts and headless runs. When a record exists, the command reads it and refuses a changed text whose sha256 no longer matches.
4. **The first slice is #394.** A Projects page runs `connect`, `detect`, per-feature confirmation and `provision` for an existing repository. Step 4 of ADR 0138 (install packages, write glue, replace the implementation, open a pull request) launches a sandbox with the integration task; the dashboard does not edit project code itself.
5. **The dashboard does not run privileged commands in the browser.** The Factory Backend forwards an approved, named action to the Factory Host, which holds the Resource Plane admin token and performs provisioning.
6. **A decision is append-only in effect.** Answering writes a new state; changing the exact text invalidates the approval.

## Rejected

- **Chat-only approvals.** No durable record, no audit trail, and a headless worker cannot continue after the conversation ends.
- **A local file or a Git commit.** Not available to the Factory Host and not private.
- **A dashboard that runs arbitrary shell commands.** Too broad; the Host action is a named, validated operation.
- **Removing the `--confirm` flags immediately.** Scripts and headless runs still need a non-browser path.

## Consequences

- New Factory Backend endpoints and a dashboard Decisions inbox.
- A Central Config Store schema and migration for decision records.
- #394 is sliced: read-only Projects page and endpoints, connect/detect/confirm, provision, then the step-4 sandbox launch.
- Tests cover exact-text immutability, authorization, state transitions and the absence of credential values.

## Amendment (2026-12-09): Decision records live in the Factory State Store

Decision 1 changes. A Decision is one row in the Factory State Store (`factory.db`, table `decisions`), owned by the Factory Backend and registered through `FactoryDatabase` ([ADR 0175](0175-factory-db-has-one-owner.md)). The Central Config Store path `decisions/<id>.yml` is retired after a one-time import.

**Why.** A Decision is factory runtime state, not project metadata: the Factory Backend owns the endpoint the dashboard answers through, and the CLI must consume the record after the browser closes. Keeping it in the Central Config Store made the Decisions page depend on GitHub configuration and left a Local Factory unable to use it ([ADR 0131](0131-local-factory.md)). `factory.db` already holds the dashboard's durable state, and its one writer and `BEGIN IMMEDIATE` transactions replace the file compare-and-swap that protected the YAML record.

**What stays.** Decisions 2 to 6 are unchanged: the operator answers in the dashboard, the exact text and SHA-256 are shown before answering, the CLI reads an approved record and refuses changed text, the dashboard runs no privileged command, and answering is append-only in effect. `who_may_answer` remains recorded but is not yet enforced beyond shared Basic Auth.

**What changes.**
- `sandboxes/sandbox/decisions/_store.py` persists to `factory.db`; `assert_no_secrets` still runs before every write.
- The CLI (`projects provision --decision`, `projects compare file --decision`) reads `GET /api/decisions/{id}` from the Factory Backend and validates with the same shared rule as the backend. It no longer opens the Central Config Store for decisions.
- `modal-sandbox state import-decisions` performs the one-time, idempotent import. It preserves IDs, states, timestamps, answers, and digests; an existing row with different content is reported, never overwritten.
- `factory.db` and its backup now carry the Decision records; the Central Config Store no longer does.

**Given up.** Git commit history is no longer the audit trail; the row keeps `created_at`, `answered_at`, `answered_by`, and the answer. A separate `decision_events` table is deferred until an append-only event history is needed.

**Scope.** The Project Feature Manifest is not affected: it lives in the Project Store ([ADR 0180](0180-factory-project-records-live-in-the-host-project-store.md)). This amendment moves Decision records only.
