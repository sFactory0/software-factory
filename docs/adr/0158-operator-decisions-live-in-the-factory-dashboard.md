# Operator Decisions Live in the Factory Dashboard

**Status**: Accepted; implementation in progress (first slice: read-only Projects page and `GET /api/projects` endpoints). Applies principle 11 of `VISION.md` and extends [ADR 0134](0134-factory-state-lives-only-in-the-central-config-store.md), [ADR 0142](0142-the-factory-absorbs-better-practices-from-the-projects-it-connects.md), [ADR 0143](0143-the-factory-hosts-ssh-key-is-pinned-once-in-the-central-config-store.md) and [ADR 0138](0138-connecting-an-existing-repository-to-the-factory.md).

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
