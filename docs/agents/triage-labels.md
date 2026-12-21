# Triage Labels

The issue workflows use three canonical labels. This file maps those workflow roles to the actual label strings used in this repo's issue tracker.

| Role                      | Label in our tracker      | Meaning                                                                                   |
| ------------------------- | ------------------------- | ----------------------------------------------------------------------------------------- |
| `needs-decision`          | `needs-decision`          | An operator decision or missing answer blocks progress until it is recorded               |
| `needs-live-verification` | `needs-live-verification` | A live check or confirmation blocks progress or acceptance until its evidence is recorded |
| `ready-for-agent`         | `ready-for-agent`         | Fully specified and settled, with no open decision or live gate; ready for an AI agent    |

`needs-decision` and `needs-live-verification` are different gates. A decision needs an answer from the operator. A live gate needs a check run against a live environment. A check that the Factory Host or a factory-repository Development Sandbox can run (ADR 0220) is still a live gate, not a decision, so the label names what is actually missing.

Apply and clear the labels by the rules in the shared pending-work contract, section "Labels and live gates" (`docs/agents/pending-work.md`). The issue records each live gate: the remaining check, the target environment and revision, the blocker, any required operator action, and the evidence that clears it.

When a workflow mentions a role (e.g. "apply the AFK-ready triage label"), use the corresponding label string from this table.

Edit the "Label in our tracker" column to match whatever vocabulary you actually use.
