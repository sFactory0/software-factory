---
name: create-pending-work
description: Triage the newest work items, resolve conflicts among them, record operator decisions and actions, and mark each item an agent can start ready-for-agent.
disable-model-invocation: true
---

# Create Pending Work

Triage the newest `count` work items (PRs and issues), whether `blocked`, unlabeled or `ready-for-agent`, or every currently free eligible work item when `count` is omitted, in one repository and unblock them so [`complete-pending-work`](../complete-pending-work/SKILL.md) can implement every part an agent can start. Legacy [Live Verification Issues](../../../docs/agents/pending-work.md#live-verification-issues) are not work items; the claim helper skips them.

The shared [pending-work contract](../../../docs/agents/pending-work.md) holds the rules; this file holds the invocation, the steps and this skill's own limits.

## Limits

- This skill records decisions, operator actions and labels (triage); it never implements code, changes repository files or branches, merges, or runs an [operator action](../../../docs/agents/pending-work.md#operator-actions). It asks an approval only as an operator decision, recorded on its item ([ADR 0250](../../../docs/adr/0250-approvals-are-decisions-and-operator-steps-are-the-only-operator-actions.md)), and never asks it in chat.
- Writes: issue bodies, comments, labels, closes and new decision issues; on PRs only labels, one evidence comment per change, and operator action and approval records in the body.
- Follow the delegation rules in [`AGENTS.md`](../../../AGENTS.md):
  - Classify with read-only subagents.
  - Name ADRs and an exit criterion in every brief.
  - Allow nested delegation only when a brief explicitly authorizes it for a major task, under `AGENTS.md`.
  - Keep coordinator context to metadata, triage reports, questions and answers.
- Settle routine engineering choices yourself under [decision authority](../../../docs/agents/pending-work.md#decision-authority) and record rationale in the issue.
- Never ask the operator a routine question; only operator decisions become questions.

## Invocation

- `$create-pending-work [count]` takes one optional positive integer. When `count` is omitted, it selects every currently free eligible work item.
- On any other argument print `Usage: create-pending-work [count]` and change nothing.
- Runs may overlap in one sandbox: each claims its work items before doing anything else, so no two runs take the same item ([work claims](../../../docs/agents/pending-work.md#work-claims)).

## Flow

```mermaid
flowchart TD
    A{"Valid argument?"} -->|No| U["Print usage, change nothing"]
    A -->|Yes| B["1. Select and claim"]
    B --> C["2. Classify and check conflicts"]
    C -->|"Answerable operator decisions"| D["3. Ask"]
    C -->|"No questions"| F["5. Label"]
    D -->|"Clear answers"| E["4. Record"]
    D -->|"Partial or ambiguous: questions stay open"| F
    E --> F
    F --> G["6. Release claims and report"]
```

## 1. Select and claim

1. Claim with the helper, never by listing items yourself.
2. Resolve the repository with `gh repo view --json nameWithOwner --jq .nameWithOwner`.
3. Run `python3 sandboxes/scripts/pending_work_claims walk --repo <owner/name> --select open` with `--count <count>` only when an explicit `count` was given; without `--count` it claims every currently free eligible item. It prints JSON with `claimed`, `held`, `failed` and `count` (`null` when omitted).
4. Do not inspect held items; report their numbers.

What the helper claims and why the selection is then fixed: [Selection](../../../docs/agents/pending-work.md#selection) and [work claims](../../../docs/agents/pending-work.md#work-claims).

## 2. Classify

1. For each selected work item, a read-only subagent applies the shared [classification brief](../../../docs/agents/pending-work.md#classification-brief). It returns a triage report: the parts an agent can start, pending blocks, routine choices, operator decisions and actions, external blockers, live checks, and whether it is already fixed or outdated.
2. Reconcile existing pending blocks first; settle routine ones in place as `Status: resolved-by-agent` with rationale and evidence.
3. Close a selected issue verified fully fixed or outdated per [issue maintenance](../../../docs/agents/pending-work.md#issue-maintenance).
4. Persist new routine choices under [decision reconciliation](../../../docs/agents/pending-work.md#recorded-answers-pending-questions-and-routing). For PR-origin choices, reuse a linked normal issue, or use [`create-issue`](../create-issue/SKILL.md) for the ordinary work record when none exists. This records agent rationale and remaining outcomes, not an operator answer or decision issue; update existing records yourself.
5. Run the [conflict check](../../../docs/agents/pending-work.md#conflict-check) across the selected items. Settle routine conflicts; a routine conflict that adds a native blocker or `Blocked by:` line also applies the `waiting-on-issue` cause label. Add each conflict that needs the operator to the question round.

## 3. Ask

- Ask every answerable operator decision in one [`detailed-questions`](../detailed-questions/SKILL.md) round.
- The helper owns question formatting and answer interpretation, including `Yes`; this caller owns decision authority, scope, and any action authorization.
- Channel and question format follow [`detailed-questions`](../detailed-questions/SKILL.md).
- What may be asked: [Asking operator questions](../../../docs/agents/pending-work.md#asking-operator-questions). Partial or ambiguous replies leave their questions open.

## 4. Record

1. Record each clear answer per the [answer-recording contract](../../../docs/agents/pending-work.md#answer-recording). Update existing pending blocks and new issue-origin answers in place yourself.
2. Only when that contract requires a new decision issue for PR-origin answers, call [`create-issue`](../create-issue/SKILL.md) once with all clear new PR-origin answers, their complete question records, origins, required outcomes, relevant deduplication context, and state/cause labels.
3. Follow the shared [skill handoffs](../../../docs/agents/pending-work.md#skill-handoffs); retain ownership of decisions, content, authorization, and existing issue maintenance.
4. Do not create a second record for an existing canonical answer, or create an issue when no new PR-origin answer requires one.

## 5. Label

1. Record each exact [operator action](../../../docs/agents/pending-work.md#operator-actions) in the body of its selected item, updating a matching record instead of adding another. An approval of an action an agent can perform is recorded as an operator decision until answered: a yes sets `Result: approved` on the action, a no or no answer leaves it open. Move an open item labeled `needs-operator-action` whose step is an approval only to `needs-operator-decision` ([ADR 0250](../../../docs/adr/0250-approvals-are-decisions-and-operator-steps-are-the-only-operator-actions.md)); operator steps keep the label.
2. Relabel each selected work item, the issue or PR it is paired with, and the direct origin of each decision answered or resolved in this run even if older than the selection, per [Labels](../../../docs/agents/pending-work.md#labels-and-live-gates): exactly one of `blocked` or `ready-for-agent`, plus its cause labels (`needs-operator-decision`, `needs-operator-action`, `approved-action-pending`, `waiting-on-issue`, `waiting-for-deployment`). Apply `approved-action-pending` to the item whose approved action has not run yet, and clear it once that action is `done` or `obsolete`. Apply `waiting-on-issue` when an open native blocker or remaining scope routed to an open origin issue gates any required part, naming the blocking issue(s) in the body, and clear it when no dependency or routed-scope gate remains.
3. Comment each change with its evidence.

## 6. Release claims

After the label changes, release every claim this run made:

- `python3 sandboxes/scripts/pending_work_claims release-own --repo <owner/name> --issues <n,...> --prs <n,...>`, passing each claimed item's number under `--issues` or `--prs` by its `kind`, plus its `linked_issues` under `--issues` and its `linked_prs` under `--prs` from the walk output.
- Report any item the helper keeps or fails to release. Ownership rules: [work claims](../../../docs/agents/pending-work.md#work-claims).

**Report:**

- claimed work items and held items;
- label changes and agent resolutions;
- recorded operator actions;
- questions asked or left open;
- issues updated or closed;
- decision issue URL or none;
- blockers and released claims.

Then stop; a later `$complete-pending-work` run implements.
