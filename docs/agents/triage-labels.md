# Triage Labels

The issue and PR workflows use these canonical labels. This file maps those workflow roles to the actual label strings used in this repo's issue tracker.

| Role                      | Label in our tracker      | Meaning                                                                                                                        |
| ------------------------- | ------------------------- | ------------------------------------------------------------------------------------------------------------------------------ |
| `blocked`                 | `blocked`                 | No agent can start any part of the item; the body records what gates it                                                        |
| `ready-for-agent`         | `ready-for-agent`         | An agent can safely start at least one part of the item now: implement, repair, or verify it                                   |
| `needs-operator-decision` | `needs-operator-decision` | An operator decision or missing answer is open                                                                                 |
| `needs-operator-action`   | `needs-operator-action`   | A step waits for the operator's approval or the operator's own hands; the body records it                                      |
| `waiting-on-issue`        | `waiting-on-issue`        | An open native blocker or remaining scope routed to an open origin issue gates any required part; the body names the blocking issue(s) |

Every open PR and issue carries exactly one of `blocked` or `ready-for-agent`, never both. Whoever opens one applies the label; an unlabeled item is new and awaits triage. An item with a part an agent can start is `ready-for-agent`, and what gates its other parts stays recorded in the body. `ready-for-agent` on a PR does not mean ready to merge; checks, review, and ADR alignment still gate the merge.

`claimed` is a process marker, not a role in the table above. A run that selects an item claims it, and removes the claim when it releases it. It sits beside `blocked` or `ready-for-agent` and never changes them. Only the thread that made a claim, or an explicit operator request, removes it.

`needs-operator-decision`, `needs-operator-action` and `waiting-on-issue` are cause labels and may sit beside either state label. `needs-operator-decision` means an operator decision, a choice between outcomes, is open; the item links to the issue holding the question. `needs-operator-action` means a step, not a choice, waits for the operator's approval or own hands; the body records the exact action. `waiting-on-issue` means an open native blocker (`blocked_by` or `Blocked by: #<n>`) or remaining scope routed to an open origin issue gates any required part of the item; the body names the blocking issue(s), and the label clears when no dependency or routed-scope gate remains. A live check has no label; it is a record in the body.

`only-live-verification` marks an issue that holds only pending post-merge live checks of merged code. It sits beside `blocked` or `ready-for-agent` and any cause label. Ordinary implementation work skips these issues; only a live verification run that the operator starts handles them.

The body of the issue or PR is the source of truth: pending questions, the live check record, blocker links, and the checklist explain a label. Record each label change in a comment with its evidence. Where the repository keeps a shared work contract for these labels, that contract owns the rules for applying and clearing them.

When a workflow mentions a role (e.g. "apply the AFK-ready triage label"), use the corresponding label string from this table.

Edit the "Label in our tracker" column to match whatever vocabulary you actually use.
