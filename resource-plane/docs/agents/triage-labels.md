# Triage Labels

The issue and PR workflows use four canonical labels. This file maps those workflow roles to the actual label strings used in this repo's issue tracker.

| Role                      | Label in our tracker      | Meaning                                                                                                                      |
| ------------------------- | ------------------------- | ---------------------------------------------------------------------------------------------------------------------------- |
| `blocked`                 | `blocked`                 | Something external prevents progress or acceptance; the body records the pending question, gate, blocker, or required action |
| `needs-decision`          | `needs-decision`          | An operator decision or missing answer blocks progress until it is recorded                                                  |
| `needs-live-verification` | `needs-live-verification` | A live check or confirmation is required before the item is accepted; evidence is recorded in the body                       |
| `ready-for-agent`         | `ready-for-agent`         | Settled and unblocked: an agent can safely implement, repair, or verify it now                                               |

Every open PR and issue carries exactly one of `blocked` or `ready-for-agent`, never both. Whoever opens one applies the label; an unlabeled item is new and is triaged by `create-pending-work`. `create-pending-work` handles `blocked`, unlabeled and `ready-for-agent` items and flips each to `ready-for-agent` once nothing blocks an agent; `complete-pending-work` handles `ready-for-agent` items, and flips one to `blocked` when it finds a decision or external prerequisite. `ready-for-agent` on a PR does not mean ready to merge; checks, review, and ADR alignment still gate the merge.

`claimed` is a process marker, not a role in the table above. A run that selects an item claims it, and removes the claim when it releases it. It sits beside `blocked` or `ready-for-agent` and never changes them. Only the thread that made a claim, or an explicit operator request, removes it ([work claims](pending-work.md#work-claims)).

`needs-decision` and `needs-live-verification` are cause labels. A decision needs an answer from the operator. A live gate needs a check run against a live environment. A check that an agent, the Factory Host, or a factory-repository Development Sandbox can run (ADR 0220) does not block: the item stays `ready-for-agent` and keeps `needs-live-verification` as a tag, and it is `blocked` only when access or another prerequisite is missing. An open origin of a pending block carries `blocked` and `needs-decision` and links to the decision issue holding the question.

The body of the issue or PR is the source of truth: pending questions, the gate record, blocker links, and the checklist explain a label. Apply and clear labels by the shared pending-work contract, section "Labels and live gates" (`docs/agents/pending-work.md`), and `docs/adr/0237-pending-work-counts-bound-the-queue-and-labels-are-the-handoff.md`. Record each change in a comment with its evidence.

When a workflow mentions a role (e.g. "apply the AFK-ready triage label"), use the corresponding label string from this table.

Edit the "Label in our tracker" column to match whatever vocabulary you actually use.
