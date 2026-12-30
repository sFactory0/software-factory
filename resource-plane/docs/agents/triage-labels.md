# Triage Labels

The issue and PR workflows use these canonical labels. This file maps those workflow roles to the actual label strings used in this repo's issue tracker.

Every workflow label belongs to one category, and its GitHub description starts with the category name.

| Category | Role                      | Label in our tracker                        | Meaning                                                                                                                                       |
| -------- | ------------------------- | ------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------- |
| Status   | `ready-for-agent`         | `ready-for-agent`                           | An agent can start at least one part of the item now: implement, repair, verify or merge it                                                  |
| Status   | `blocked`                 | `blocked`                                   | No agent can start any part of the item; a cause label and the body record what gates it                                                     |
| Cause    | `needs-operator-decision` | `needs-operator-decision`                   | An operator decision is open, including an approval of an action an agent can perform; the item body records the question or action |
| Cause    | `needs-operator-action`   | `needs-operator-action`                     | A step no agent can perform, even when asked, such as a sign-in or saving a credential, waits for the operator's own hands; the body records it |
| Cause    | `approved-action-pending` | `approved-action-pending`                   | An operator approved an action that has not run yet; `complete-pending-work` with `deploy` runs it in Phase 2, and the label clears when it is done or obsolete |
| Cause    | `waiting-on-issue`        | `waiting-on-issue`                          | An open native blocker or remaining scope routed to an open origin issue gates a required part; the body names the blocking issue(s)       |
| Cause    | `waiting-for-deployment`  | `waiting-for-deployment`                    | A required part of an issue waits for a deployment that `complete-pending-work` with `deploy` performs in Phase 2; that run clears the label |
| Process  | `claimed`                 | `claimed`                                   | A pending-work run holds this item; its claim comment names the thread                                                                        |
| Kind     | GitHub issue type         | `Bug`, `Feature`, `Task` (types, not labels) | What the item is; optional, because a repository without issue types creates untyped issues                                                 |

Every open PR and issue carries exactly one of `blocked` or `ready-for-agent`, never both. Whoever opens one applies the label; an unlabeled item is new and awaits triage by `complete-pending-work`. An item with a part an agent can start is `ready-for-agent`, and what gates its other parts stays recorded in the body. `ready-for-agent` on a PR does not mean ready to merge; checks, review, and ADR alignment still gate the merge.

Cause labels may sit beside either state label. Add each cause label whenever its gate holds, on a blocked or a ready item; a blocked item carries at least one. `needs-operator-decision` means an operator decision is open: a choice between outcomes, or an approval of an action an agent can perform. `complete-pending-work` records it in the item body, `list-operator-decisions` asks the operator and saves the answer in the body, and `complete-pending-work` applies and clears the label once every decision is answered, resolved-by-agent or obsolete. `needs-operator-action` means a step no agent can perform, even when asked, waits for the operator's own hands, such as a sign-in; the body records the exact step, `list-operator-decisions` saves a report that it is done, and only `complete-pending-work` verifies a reported-done step read-only and clears the label when no operator step is pending. `approved-action-pending` means an approved action has not run yet; `complete-pending-work` applies it when a recorded approval is yes, `complete-pending-work` with `deploy` runs the action in Phase 2, and it clears the label when the action is done or obsolete. `waiting-on-issue` means an open native blocker (`blocked_by` or `Blocked by: #<n>`) or remaining scope routed to an open origin issue gates any required part of the item; the body names the blocking issue(s), and the label clears when no dependency or routed-scope gate remains. `waiting-for-deployment` applies to issues only. Add it when a part needs a deployment that `complete-pending-work` with `deploy` performs in Phase 2; that run clears it after its rollout, or after a failed rollout whose blocker it records (keeping it on any item whose required code failed to merge in Phase 1). `complete-pending-work` never asks the operator and never performs an operator step; `list-operator-decisions` changes no labels, verifies nothing, implements nothing, and runs no action.

`claimed` is a process marker, not a status or a cause. A run that selects an item claims it, and removes the claim when it releases it. It sits beside `blocked` or `ready-for-agent` and never changes them. Only the thread that made a claim, or an explicit operator request, removes it.

Kind is the GitHub issue type: bug reports use `Bug`, feature requests use `Feature`, and ordinary work uses `Task`.

Labels outside this table, such as `documentation`, `accessibility` and GitHub's defaults, are topic labels. The workflows never read them.

The body of the issue or PR is the source of truth: pending operator questions, approvals and steps, the live check record, blocker links, and the checklist explain a label. New operator requests are recorded in the body of the item they gate; existing decision issues remain valid. Record each label change in a comment with its evidence. Where the repository keeps a shared work contract for these labels, that contract owns the rules for applying and clearing them.

When a workflow mentions a role (e.g. "apply the AFK-ready triage label"), use the corresponding label string from this table.

Edit the "Label in our tracker" column to match whatever vocabulary you actually use.
