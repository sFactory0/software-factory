# Agents Never Terminate Sandboxes They Did Not Create

**Status**: Accepted (operator decision, 2026-12-22); implemented in AGENTS.md, the pending-work contract and the deploy skill; amended 2026-12-24: the cited `close-modal-sandboxes` skill is not on main (see Amendment).

Builds on [ADR 0236](0236-routine-engineering-decisions-belong-to-agents.md). Cross-references [ADR 0232](0232-agent-sessions-for-autonomous-factory-dashboard-testing.md) decision 4 and [ADR 0121](0121-explicit-sandbox-selection-replaces-prime-sandbox.md) decision 6, which stay unchanged.

## Context

The operator stated the rule in GitHub issue #728: "And remember: never terminate sandboxes you yourself did not create." They asked that it be recorded as an ADR rule, so that an AI agent does not terminate any sandbox it did not create.

The repository did not record this boundary. [ADR 0121](0121-explicit-sandbox-selection-replaces-prime-sandbox.md) decision 6 covers only a Builder Workspace: deleting one never terminates its sandbox. [ADR 0232](0232-agent-sessions-for-autonomous-factory-dashboard-testing.md) decision 4 gives an Agent Session the same dashboard terminations as the operator and leaves which actions are authorized to task instructions. The `deploy-core-factory-stack` skill terminates only the verification sandbox its run launched. The `close-modal-sandboxes` skill closes sandboxes by name or ID and checks no creator. The server does not enforce the boundary today.

The operator's word "created" needs one reading. This decision takes the narrowest one that matches the existing skill wording: a run created a sandbox only when that run submitted its launch.

## Decision

1. **Created means launched by the current run.** A sandbox counts as created by an agent only when that agent's current run submitted its launch. Recording the submitting identity across runs would require new sandbox records, which this decision does not add.
2. **Every other sandbox is operator-only.** Pre-existing sandboxes, sandboxes created by the operator or another actor, and sandboxes whose creator is unknown may be terminated only by the operator. An agent that finds one reports it and gives the operator the termination command instead of running it.
3. **Verification sandboxes are terminated only by the run that launched them.** A verification run terminates the sandbox it launched and confirms it is gone. It never terminates another run's sandbox to clean up.
4. **Policy only.** This rule restricts agent authority through instructions. It adds no server-side permission and changes no code. [ADR 0232](0232-agent-sessions-for-autonomous-factory-dashboard-testing.md) decision 4 leaves dashboard permissions as they are, and this rule is the kind of task instruction that decision says governs authorization. [ADR 0121](0121-explicit-sandbox-selection-replaces-prime-sandbox.md) decision 6 is unchanged.

```mermaid
flowchart TD
    S[Sandbox to terminate] --> Q{Launched by this run?}
    Q -->|Yes, verification or cleanup of its own sandbox| T[Agent may terminate and confirm it is gone]
    Q -->|No: pre-existing, operator-created or unknown creator| O[Operator only: agent reports and gives the command]
```

## Consequences

- `AGENTS.md` states the rule under its Rules section. The [pending-work decision-authority section](../agents/pending-work.md#decision-authority) makes termination of a sandbox the run did not launch reserved to the operator. The `deploy-core-factory-stack` and `close-modal-sandboxes` skills state the same boundary.
- The operator terminates sandboxes that agents did not create, for example from the Factory Dashboard. Agents never clean them up.
- A server-side creator check, or any change to what Agent Session terminations are permitted to do, is a separate decision with its own record.
- Existing sandboxes whose creator is unknown stay in place until the operator decides on each one.

## Amendment (2026-12-24): close-modal-sandboxes skill removed

The `close-modal-sandboxes` skill cited at lines 11 and 31 is not present on `main`: no skill directory or tracked file of that name exists. Those citations are kept as historical text.

Sandboxes are terminated on `main` through these paths:

- `POST /api/sandboxes/{sandbox_id}/terminate` in `sandboxes/sandbox/web.py`, the Factory Dashboard termination endpoint.
- `manage_sandboxes.py --terminate` in `sandboxes/scripts/manage_sandboxes.py`.

Decisions 1–4 and the Consequences rule are unchanged.

## Amendment: approved terminations (2026-12-29)

The [ADR 0250](0250-approvals-are-decisions-and-operator-steps-are-the-only-operator-actions.md) amendment lets an approval name a sandbox the run did not launch. An agent terminates that sandbox only under an approval naming it, and re-checks the named target immediately before terminating. Decisions 1–4 otherwise stand: an agent never terminates an unnamed sandbox it did not create.
