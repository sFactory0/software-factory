---
name: create-pending-work
description: Triage the newest work items, resolve conflicts, ask and record operator decisions, approvals and operator steps, verify operator-reported-done operator steps read-only, own needs-operator-decision and needs-operator-action labels, and mark each item an agent can start ready-for-agent; with no count, repeat only its own triage until no new free work it can progress on remains.
disable-model-invocation: true
---

# Create Pending Work

Triage the newest `count` work items (PRs and issues), explicit `#<id>` work items, or every currently free eligible work item when `count` is omitted, whether `blocked`, unlabeled or `ready-for-agent`, in one repository and unblock them so [`complete-pending-work`](../complete-pending-work/SKILL.md) can implement or deploy every part an agent can start. This is the only operator-facing pending-work skill: it asks and records operator decisions, approvals and operator steps, verifies operator-reported-done operator steps read-only, and owns the lifecycle of `needs-operator-decision` and `needs-operator-action`. With `count` omitted and no `#<id>` given it repeats only its own procedure when a pass created or freed new free work it can make progress on now ([repeat rules](../../../docs/agents/pending-work.md#repeat-rules)); it never re-asks an unanswered or declined decision or re-handles an unchanged item in the same invocation. An explicit `count` or `#<id> ...` is one bounded pass.

The shared [pending-work contract](../../../docs/agents/pending-work.md) holds the rules; this file holds the invocation, the steps and this skill's own limits.

## Limits

- This skill records decisions, approvals, operator actions and labels (triage); it never implements code, changes repository files or branches, merges, or runs an approved [operator action](../../../docs/agents/pending-work.md#operator-actions). It asks each approval as an operator decision in the one [`detailed-questions`](../detailed-questions/SKILL.md) chat round (plain chat text) and records the answer on its item ([ADR 0250](../../../docs/adr/0250-approvals-are-decisions-and-operator-steps-are-the-only-operator-actions.md)). It verifies operator-reported-done operator steps read-only only after the operator reports them done; it never performs a step or an approved action.
- It applies `approved-action-pending` when an approval is answered yes, and never clears `approved-action-pending`; clearing it belongs to `complete-pending-work` with `deploy` (Phase 2) after it runs the action or finds it obsolete. It owns and clears `needs-operator-decision` and `needs-operator-action`; `complete-pending-work` never clears them in either phase.
- Writes: issue bodies, comments, labels, closes and new decision issues; on PRs only labels, one evidence comment per change, and operator action and approval records in the body.
- Follow the delegation rules in [`AGENTS.md`](../../../AGENTS.md):
  - Classify with read-only subagents.
  - Name ADRs and an exit criterion in every brief.
  - Allow nested delegation only when a brief explicitly authorizes it for a major task, under `AGENTS.md`.
  - Keep coordinator context to metadata, triage reports, questions and answers.
- Settle routine engineering choices yourself under [decision authority](../../../docs/agents/pending-work.md#decision-authority) and record rationale in the issue.
- Never ask the operator a routine question; only operator decisions become questions.
- With `count` omitted it repeats only its own procedure under the shared [repeat rules](../../../docs/agents/pending-work.md#repeat-rules); it never starts another skill's procedure, re-asks an unanswered or declined decision, or re-handles an unchanged item within one invocation. Claims stay held across repeat passes and release once at the end.

## Invocation

- `$create-pending-work [count | #<id> ...]` takes either one optional positive integer `count` OR one or more explicit `#<positive-integer>` GitHub IDs (mutually exclusive). Explicit `#<id> ...` runs one bounded pass on only those named items (and their open linked groups) with no repeat. Without `#<id>`: an explicit `count` is one bounded pass capped at `count` with no repeat. When `count` is omitted, it selects every currently free eligible work item. It then repeats only its own procedure under the [repeat rules](../../../docs/agents/pending-work.md#repeat-rules) while a pass creates or frees new free work it can make progress on now.
- On any other argument — including a non-integer or non-positive count, mixed `count` and `#<id>`, duplicate IDs, or malformed IDs such as `#0` or `#abc` — print exactly `Usage: create-pending-work [count | #<id> ...]` and change nothing.
- Runs may overlap in one sandbox: each claims its work items before doing anything else, so no two runs take the same item. Claims stay held across repeat passes and release once at the end of the run ([work claims](../../../docs/agents/pending-work.md#work-claims)).

## Flow

```mermaid
flowchart TD
    A{"Valid argument?"} -->|No| U["Print Usage: create-pending-work [count | #<id> ...], change nothing"]
    A -->|"Explicit #<id> ..."| T["1. Claim exact IDs (--select open, fail-all)"]
    T -->|"Refused (exit 2)"| R["Report each refused/held ID and reason, change nothing"]
    T -->|"Claimed"| C["2. Classify and check conflicts"]
    A -->|"count or omitted"| B["1. Select and claim"]
    B --> C
    C -->|"Answerable operator decisions"| D["3. Ask"]
    C -->|"No questions"| F["5. Label and own operator labels"]
    D -->|"Clear answers"| E["4. Record"]
    D -->|"Partial or ambiguous: questions stay open"| F
    E --> F
    F --> G{"6. count omitted (no #<id>) and pass created or freed new progressable free work?"}
    G -->|Yes| B
    G -->|"No, explicit count, or #<id>"| H["7. Release claims and report once"]
```

## 1. Select and claim

1. Claim with the helper, never by listing items yourself.
2. Resolve the repository with `gh repo view --json nameWithOwner --jq .nameWithOwner`.
3. **When `#<id>` tokens are given:** strip the leading `#` from each token and run `python3 sandboxes/scripts/pending_work_claims claim-ids --repo <owner/name> --select open --ids <n,...>`. It accepts any state label (`blocked`, unlabeled, or `ready-for-agent`) and prints JSON with `select`, `ids`, `claimed` (each with `linked_issues` and `linked_prs`), `held`, `failed` and `refused`. If it exits `2` (`refused`), change nothing and report each refused/held ID and its reason, then stop. If it exits `1` (`failed`), report each failed item before proceeding with any claimed items (or stop if none were claimed).
4. **When `count` is given or omitted:** run `python3 sandboxes/scripts/pending_work_claims walk --repo <owner/name> --select open` with `--count <count>` only when an explicit `count` was given; without `--count` it claims every currently free eligible item. It prints JSON with `claimed`, `held`, `failed` and `count` (`null` when omitted). Claims from earlier passes stay held and are not claimed again.
5. Do not inspect held items; report their numbers.

What the helper claims and why the selection is then fixed: [Selection](../../../docs/agents/pending-work.md#selection) and [work claims](../../../docs/agents/pending-work.md#work-claims).

## 2. Classify

1. For each selected work item, a read-only subagent applies the shared [classification brief](../../../docs/agents/pending-work.md#classification-brief). It returns a triage report: the parts an agent can start, pending blocks, routine choices, operator decisions and actions, external blockers, live checks, and whether it is already fixed or outdated.
2. Reconcile existing pending blocks first; settle routine ones in place as `Status: resolved-by-agent` with rationale and evidence.
3. Close a selected issue verified fully fixed or outdated per [issue maintenance](../../../docs/agents/pending-work.md#issue-maintenance).
4. Persist new routine choices under [decision reconciliation](../../../docs/agents/pending-work.md#recorded-answers-pending-questions-and-routing). For PR-origin choices, reuse a linked normal issue, or use [`create-issue`](../create-issue/SKILL.md) for the ordinary work record when none exists. This records agent rationale and remaining outcomes, not an operator answer or decision issue; update existing records yourself.
5. Run the [conflict check](../../../docs/agents/pending-work.md#conflict-check) across the selected items. Settle routine conflicts; a routine conflict that adds a native blocker or `Blocked by:` line also applies the `waiting-on-issue` cause label. Add each conflict that needs the operator to the question round.

## 3. Ask

- Ask every answerable operator decision in one [`detailed-questions`](../detailed-questions/SKILL.md) round, including every approval of an action an agent can perform.
- The helper owns question formatting and answer interpretation, including `Yes`; this caller owns decision authority, scope, and any action authorization.
- Channel and question format follow [`detailed-questions`](../detailed-questions/SKILL.md).
- What may be asked: [Asking operator questions](../../../docs/agents/pending-work.md#asking-operator-questions). Partial or ambiguous replies leave their questions open.
- When the operator reports an operator step done, verify it read-only; never perform the step or an approved action.

## 4. Record

1. Record each clear answer per the [answer-recording contract](../../../docs/agents/pending-work.md#answer-recording). Update existing pending blocks and new issue-origin answers in place yourself.
2. Only when that contract requires a new decision issue for PR-origin answers, call [`create-issue`](../create-issue/SKILL.md) once with all clear new PR-origin answers from the run, their complete question records, origins, required outcomes, relevant deduplication context, and state/cause labels. If a later repeat pass adds a PR-origin answer, update that same decision issue instead of creating a second.
3. Follow the shared [skill handoffs](../../../docs/agents/pending-work.md#skill-handoffs); retain ownership of decisions, content, authorization, and existing issue maintenance.
4. Do not create a second record for an existing canonical answer, or create an issue when no new PR-origin answer requires one.

## 5. Label and own operator labels

1. Record each exact [operator action](../../../docs/agents/pending-work.md#operator-actions) in the body of its selected item, updating a matching record instead of adding another. An approval of an action an agent can perform is recorded as an operator decision until answered: a yes sets `Result: approved` on the action and applies `approved-action-pending`; a no or no answer leaves it open. Move an open item labeled `needs-operator-action` whose step is an approval only to `needs-operator-decision` ([ADR 0250](../../../docs/adr/0250-approvals-are-decisions-and-operator-steps-are-the-only-operator-actions.md)); operator steps keep the label.
2. Relabel each selected work item, the issue or PR it is paired with, and the direct origin of each decision answered or resolved in this run even if older than the selection, per [Labels](../../../docs/agents/pending-work.md#labels-and-live-gates): exactly one of `blocked` or `ready-for-agent`, plus its cause labels (`needs-operator-decision`, `needs-operator-action`, `approved-action-pending`, `waiting-on-issue`, `waiting-for-deployment`). Apply `approved-action-pending` only when a yes answer approves an action that has not run; never clear it, because `complete-pending-work` with `deploy` owns clearing it when the action is `done` or `obsolete`. Apply `waiting-on-issue` when an open native blocker or remaining scope routed to an open origin issue gates any required part, naming the blocking issue(s) in the body, and clear it when no dependency or routed-scope gate remains.
3. Own the lifecycle of `needs-operator-decision` and `needs-operator-action`: apply each label while its gate exists and clear `needs-operator-decision` once every decision is `answered`, `resolved-by-agent`, or obsolete. Clear `needs-operator-action` only when no operator step is pending; when the operator reports a step done, verify it read-only and record the evidence in a comment before clearing the label. Never clear `approved-action-pending`, and never ask `complete-pending-work` to verify or clear an operator label.
4. Comment each change with its evidence.

## 6. Repeat or finish

1. When `count` is omitted and no `#<id>` was given, repeat steps 1–5 in the same invocation only when this pass created or freed new free work this skill can make progress on now, such as by recording an answer or resolution, settling a routine choice or conflict, or closing an issue. Selected-item claims from earlier passes stay held; release nothing yet.
2. Never re-ask an unanswered or declined operator decision and never re-handle an unchanged item within the same invocation. Remaining unanswered or declined decisions, operator steps and blockers end that item and are reported; they do not start another pass.
3. A pass that creates or frees no new progressable free work ends the run and continues to step 7. Never wait, sleep or poll for future work. With an explicit `count` or `#<id> ...`, do not repeat; finish the one bounded pass and continue to step 7.

## 7. Release claims and report

After the final pass's label changes, release every claim this run made across every pass once:

- `python3 sandboxes/scripts/pending_work_claims release-own --repo <owner/name> --issues <n,...> --prs <n,...>`, passing each claimed item's number under `--issues` or `--prs` by its `kind`, plus its `linked_issues` under `--issues` and its `linked_prs` under `--prs` from the `walk` or `claim-ids` JSON output.
- Report any item the helper keeps or fails to release. Ownership rules: [work claims](../../../docs/agents/pending-work.md#work-claims).

**Report:**

- claimed work items and held items across all passes;
- label changes, verified operator steps and agent resolutions;
- recorded operator actions;
- questions asked or left open;
- issues updated or closed;
- decision issue URL or none;
- blockers and released claims.

Then stop; this skill implements nothing and starts no other skill's procedure. A later `complete-pending-work` invocation delivers ready items, and adding `deploy` also runs Phase 2 for approved actions and live checks.
