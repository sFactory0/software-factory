# Triage Labels

The issue workflows use four canonical labels. This file maps those workflow roles to the actual label strings used in this repo's issue tracker.

| Role                      | Label in our tracker      | Meaning                                                                                                                       |
| ------------------------- | ------------------------- | ----------------------------------------------------------------------------------------------------------------------------- |
| `blocked`                 | `blocked`                 | An external gate blocks progress or acceptance; open the issue for the pending question, gate record, blocker, or checklist  |
| `needs-decision`          | `needs-decision`          | An operator decision or missing answer blocks progress until it is recorded                                                   |
| `needs-live-verification` | `needs-live-verification` | A live check or confirmation blocks progress or acceptance until its evidence is recorded                                     |
| `ready-for-agent`         | `ready-for-agent`         | Fully specified and settled, with no open decision or live gate; ready for an AI agent                                        |

`blocked` is the umbrella label on every blocked open issue; it applies to issues only, never PRs, and never appears together with `ready-for-agent`. An open issue is blocked when an unanswered operator decision or pending block (including its open originating issue), a live gate, an open native blocker or remaining scope routed to an open issue, or a required operator action or checklist item waits on something external. Settled implementable work and ordinary open requests are not blocked. The issue body is the source of truth: pending questions, the gate record, blocker links, and the checklist explain why.

`needs-decision` and `needs-live-verification` are the cause labels and keep their meanings. A decision needs an answer from the operator. A live gate needs a check run against a live environment. A check that the Factory Host or a factory-repository Development Sandbox can run (ADR 0220) is still a live gate, not a decision, so the label names what is actually missing. An open originating issue of a pending block carries `blocked` and `needs-decision` and links to the decision issue holding the question.

Apply and clear the labels by the rules in the shared pending-work contract, section "Labels and live gates" (`docs/agents/pending-work.md`), and the decision in `docs/adr/0228-blocked-issues-carry-a-blocked-label.md`. `create-pending-work` reconciles the labels across every open issue each run; `complete-pending-work` updates the issues it creates or handles, including verification originals and matching bug issues in its qualifying live verification phase (ADR 0230). Record each change in an issue comment with its evidence. The issue records each live gate: the remaining check, the target environment and revision, the blocker, any required operator action, and the evidence that clears it.

When a workflow mentions a role (e.g. "apply the AFK-ready triage label"), use the corresponding label string from this table.

Edit the "Label in our tracker" column to match whatever vocabulary you actually use.
