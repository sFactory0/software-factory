# Triage Labels

The issue and PR workflows use three canonical labels. This file maps those workflow roles to the actual label strings used in this repo's issue tracker.

| Role                      | Label in our tracker      | Meaning                                                                                                                            |
| ------------------------- | ------------------------- | ---------------------------------------------------------------------------------------------------------------------------------- |
| `blocked`                 | `blocked`                 | Something external prevents progress or acceptance; the body records the pending question, live check, blocker, or required action |
| `needs-decision`          | `needs-decision`          | An operator decision or missing answer blocks progress until it is recorded                                                        |
| `ready-for-agent`         | `ready-for-agent`         | Settled and unblocked: an agent can safely implement, repair, or verify it now                                                     |

Every open PR and issue carries exactly one of `blocked` or `ready-for-agent`, never both. Whoever opens one applies the label; an unlabeled item is new and awaits triage. `ready-for-agent` on a PR does not mean ready to merge; checks, review, and ADR alignment still gate the merge.

`claimed` is a process marker, not a role in the table above. A run that selects an item claims it, and removes the claim when it releases it. It sits beside `blocked` or `ready-for-agent` and never changes them. Only the thread that made a claim, or an explicit operator request, removes it.

`needs-decision` is a cause label: an operator decision is open. An item waiting on a recorded question carries `blocked` and `needs-decision` and links to the issue holding that question. A live check has no label; it is a record in the body.

`only-live-verification` marks an issue that holds only pending post-merge live checks of merged code. It sits beside `blocked` or `ready-for-agent`. Ordinary implementation work skips these issues; only a live verification run that the operator starts handles them.

The body of the issue or PR is the source of truth: pending questions, the live check record, blocker links, and the checklist explain a label. Record each label change in a comment with its evidence. Where the repository keeps a shared work contract for these labels, that contract owns the rules for applying and clearing them.

When a workflow mentions a role (e.g. "apply the AFK-ready triage label"), use the corresponding label string from this table.

Edit the "Label in our tracker" column to match whatever vocabulary you actually use.
