# Post-Merge Checks Stay on Their Issues, and Labels Have Four Categories

**Status**: Accepted (operator design confirmation through Align Design, 2026-12-28); implemented in the pending-work contract, the skills, the claim helper and the issue-creation paths. **Amends**: [ADR 0228](0228-blocked-issues-carry-a-blocked-label.md), [ADR 0237](0237-pending-work-counts-bound-the-queue-and-labels-are-the-handoff.md), [ADR 0242](0242-complete-live-verification-deploys-and-verifies.md) (decisions 1, 2 and 6) and [ADR 0244](0244-operator-actions-are-approved-once-and-blocked-means-nothing-can-start.md) (cause labels and the claim set).

## Context

[ADR 0242](0242-complete-live-verification-deploys-and-verifies.md) moved every post-merge live check into a separate Live Verification Issue. `complete-pending-work` therefore never verified live, and a check that the sandbox could run waited for the operator. A check is already recorded in the body of the issue it came from, so the separate issue was a second record to keep in step. The label set also mixed states, causes, kinds and process markers in one list, so the labels alone did not show why an item was stuck.

## Decision

1. **Checks stay on their origin issue.** Each post-merge check is a `### Task <k>` record in the origin issue's `## Live checks` section. No Live Verification Issue is created. Existing ones keep their tasks and close when every task passes or is obsolete.
2. **`complete-pending-work` runs the checks it can.** After a merge it runs every check whose required revision is merged and that needs no deployment, no operator action, no approval and no destructive or live-state change, from its sandbox's checkout of merged `main`. A check it cannot run stays on its issue with the cause that gates it. It still never deploys.
3. **`waiting-for-deployment` is a fourth cause label.** It marks an issue whose part needs a deployment that only `complete-live-verification` performs. Triage and `complete-pending-work` add it. `complete-live-verification` claims those issues, deploys when a check needs it, runs the checks, clears the label and sets the status. A pull request never carries it.
4. **Four label categories.** Status: exactly one of `ready-for-agent` or `blocked` on every open PR and issue. Cause: every gate that holds a part back has its label, and a blocked item has at least one. Kind: the GitHub issue type (`Bug`, `Feature` or `Task`), which is optional. Process: `claimed`. Topic labels such as `documentation` stay outside the workflow.
5. **Kind is an issue type, not a label.** Bug reports and feature requests are created with the `Bug` and `Feature` types. The creation paths send the type, and a repository that rejects it gets the issue without one.
6. **Retirements.** `needs-live-verification` is deleted, as ADR 0242 already retired it. `bug` and `enhancement` are deleted once the creation paths that set types are deployed. `only-live-verification` is deleted when its last legacy issue closes.

## Rejected alternatives

- **Keep one Live Verification Issue per run, as ADR 0242 wrote it.** A check that the sandbox could run would wait for the operator, and the check would be recorded in two places.
- **Keep only the cause labels and drop `blocked`.** `blocked` says whether an item can start at all. An item with `needs-operator-action` can still have a startable part, so the cause labels alone cannot answer that.
- **Add a fourth kind label instead of issue types.** Issue types already carry the kind, and a second marker would repeat them.
- **Put `waiting-for-deployment` on pull requests.** A deployment of `main` cannot test a pre-merge check, so the label would never clear.

## Consequences

- More issues stay open until their checks pass, and each shows why in its cause labels.
- `complete-pending-work` runs live checks against real services from its sandbox. Those checks must stay non-destructive; anything else waits for `complete-live-verification`.
- Repositories without issue types get untyped issues, so the kind is optional there.
- Labels change on GitHub only after the merged code is in place. An old label is deleted only after its replacement works, or after its last issue closes.
